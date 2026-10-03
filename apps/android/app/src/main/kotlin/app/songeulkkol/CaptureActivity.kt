package app.songeulkkol

import android.app.AlertDialog
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.os.Trace
import android.util.Log
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.ink.authoring.InProgressStrokeId
import androidx.ink.authoring.InProgressStrokesFinishedListener
import androidx.ink.authoring.InProgressStrokesView
import androidx.ink.strokes.Stroke
import app.songeulkkol.capture.CaptureSession
import app.songeulkkol.capture.CaptureSessionException
import app.songeulkkol.capture.InkStrokes
import app.songeulkkol.capture.InputPoint
import app.songeulkkol.capture.PendingStrokes
import app.songeulkkol.capture.RoleGuide
import app.songeulkkol.capture.SaveQueue
import app.songeulkkol.capture.SaveQueueException
import app.songeulkkol.capture.StrokeConverter
import uniffi.ink_contract.Command
import uniffi.ink_contract.InputSource
import uniffi.ink_contract.Role
import uniffi.mobile_bridge.BridgeException
import uniffi.mobile_bridge.affectedGlyphs

/**
 * 독립 네이티브 작성 화면. 필기 중 입력·잉크 표시·실행 취소를 이 화면이 소유한다.
 *
 * 한 음절을 버튼 없이 이어 쓴다. 획을 확정할 때마다 세션이 역할을 다시 나누고, 화면은 획과 경계 막대를 역할 색으로 칠한다.
 * 틀리면 경계 막대로 고친다(JAMO_PIPELINE 4절). iOS `CaptureViewController`와 같은 흐름이다.
 *
 * 입력 경로에서는 Ink 호출, 문맥 고정, 예비 점 기록만 한다. 확정 획의 변환·저장 큐 넣기는 Ink의 완료 콜백에서,
 * 저장·원본 직렬화는 `SaveQueue`의 저장 스레드에서 처리한다. 완료 콜백 전에 화면이 멈추면 예비 점으로 먼저 저장한다.
 * 표본에 들어갈 때 저장된 획을 다시 그리며, 그동안 입력을 막는다.
 */
class CaptureActivity : ComponentActivity(), InProgressStrokesFinishedListener {
    private companion object {
        const val TOOL_WIDTH_DP = 6f
        const val FONT_FAMILY = "손글꼴 프로토타입"
        const val AI_FONT_FAMILY = "손글꼴 AI"
        const val LOG_TAG = "Songeulkkol"
        /** 고친 뒤 미리보기에서 따로 보여 주는 영향받은 글자 수 상한(브리지 `affected_glyphs`의 대표 수와 같다). */
        const val MAX_CHANGED_SHOWN = 8
        /**
         * 분할 모델 판 조각 고르기 설정(`docs/PIECE_QUALITY_PLAN.md` 14절, 라벨 250개로 정함): 슬롯마다 후보 10개, 원래 IoU 일치도,
         * 임계값은 불량률 상한 15%에서 고른 값(거의 거르지 않는다), 후보 1개 슬롯도 쓴다.
         */
        val roleColors = mapOf(Role.L to Color.rgb(0, 122, 255), Role.V to Color.rgb(255, 59, 48), Role.T to Color.rgb(52, 199, 89))
        val roleNames = mapOf(Role.L to "초성", Role.V to "중성", Role.T to "종성")
    }

    private val kind by lazy {
        intent.getStringExtra(SongeulkkolApp.EXTRA_PROJECT)?.let(SongeulkkolApp.Kind::valueOf) ?: SongeulkkolApp.Kind.AI
    }
    private val project get() = (application as SongeulkkolApp).project(kind)
    private val session get() = project.session
    private val saveQueue get() = project.saveQueue

    private lateinit var canvasView: CaptureCanvasView
    private lateinit var inkView: InProgressStrokesView
    private lateinit var prompt: TextView
    private lateinit var saveStatus: TextView
    private lateinit var boundaryBar: BoundaryBarView
    private val editButtons = mutableListOf<Button>()
    private lateinit var generateButton: Button
    private lateinit var previousButton: Button
    private lateinit var nextButton: Button
    /** 화면이 보여 주는 모드. 미리보기에서 글자 고치기를 시작하고 돌아오면 [syncMode]가 바뀐 세션으로 다시 맞춘다(연달아 고쳐 모드는 같아도 세션이 다르면 맞춘다). */
    private var shownSession: CaptureSession? = null
    /** debug 빌드의 규칙 기반 236자 프로젝트에서 쓴 글자로 AI 생성을 시험한다(AI 프로젝트는 `generateButton`이 AI다). */
    private var aiButton: Button? = null
    private var progress: AlertDialog? = null

    private val toolWidthPx by lazy { TOOL_WIDTH_DP * resources.displayMetrics.density }
    /** 역할별 브러시. 불변이라 펜 다운·복원마다 새로 만들지 않는다. */
    private val brushes by lazy { roleColors.mapValues { (_, color) -> InkStrokes.brush(color, toolWidthPx) } }

    /** 디버그 빌드만 손가락·마우스 입력을 받는다(에뮬레이터 확인용). 측정용 release 빌드는 펜만 받는다. */
    private val acceptsFinger by lazy { applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0 }

    /** 펜 다운 때 고정한 문맥과 예비 점. Ink가 확정 획을 넘길 때까지 유지한다. */
    private val pending = PendingStrokes<InProgressStrokeId>()
    private var currentStroke: InProgressStrokeId? = null
    private var currentPointer = MotionEvent.INVALID_POINTER_ID
    private var currentStart = 0L
    /** 복원·다시 그리기·생성이 정한 입력 허용 여부. 저장 밀림과 합쳐 [canInput]으로 판단한다. */
    private var inputEnabled = false
    /** 커밋되지 않은 획이 한도를 넘었다. 대기열이 빌 때까지 다음 펜 다운과 버튼을 막는다. */
    private var saveBacklogged = false
    private val canInput get() = inputEnabled && !saveBacklogged
    private var isGenerating = false
    private var needsRedraw = false
    /** 마지막 복원 요청 번호. 결과가 오면 이 번호와 같을 때만 반영한다. */
    private var redrawGeneration = 0
    /** 세션 복원 전에는 칸 크기가 바뀌어도 다시 그리지 않는다(입력이 복원 전에 열리지 않게). */
    private var isRestored = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        title = "작성"

        prompt = TextView(this).apply {
            textSize = 24f
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
        }
        saveStatus = TextView(this).apply {
            textSize = 12f
            gravity = Gravity.CENTER
            setTextColor(Color.GRAY)
        }
        canvasView = CaptureCanvasView(this).apply { onCellChanged = ::cellChanged }
        inkView = InProgressStrokesView(this).apply {
            addFinishedStrokesListener(this@CaptureActivity)
            setOnTouchListener(::onTouch)
        }

        fun button(label: String, action: () -> Unit) = Button(this).apply {
            text = label
            setOnClickListener { action() }
        }
        fun row(vararg buttons: Button) = LinearLayout(this).apply {
            for (b in buttons) addView(b, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        }
        boundaryBar = BoundaryBarView(this, roleColors).apply { onBoundaries = ::setBoundaries }
        val undoButton = button("되돌리기") { undo() }
        val rewriteButton = button("글자 다시 쓰기") { rewrite() }
        previousButton = button("이전 글자") { previousSample() }
        nextButton = button("다음 글자") { nextSample(force = false) }
        editButtons += listOf(undoButton, rewriteButton, previousButton, nextButton)
        generateButton = button(generateLabel()) {
            when {
                project.isFixing -> finishFix(force = false)
                kind == SongeulkkolApp.Kind.AI -> generateAi()
                else -> generate()
            }
        }
        if (kind != SongeulkkolApp.Kind.AI && acceptsFinger) aiButton = button("AI로 만들기") { generateAi() }

        setContentView(
            LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                padForSystemBars(extra = 16)
                addView(prompt)
                addView(saveStatus)
                // 캔버스는 칸보다 넓다. 칸 밖으로 나간 획도 자르지 않고 기록한다.
                addView(
                    FrameLayout(this@CaptureActivity).apply {
                        addView(canvasView)
                        addView(inkView)
                    },
                    LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f),
                )
                addView(boundaryBar)
                addView(row(undoButton, rewriteButton))
                addView(row(previousButton, nextButton, generateButton))
                aiButton?.let { addView(row(it)) }
            },
        )
        saveQueue.onStatus = ::show
        onBackPressedDispatcher.addCallback(this, deferBack)
        shownSession = session
        applyMode()
        refresh()
        restore()
    }

    override fun onStart() {
        super.onStart()
        if (isRestored && shownSession !== session) syncMode()
    }

    private fun generateLabel() = when {
        project.isFixing -> "고치기 완료"
        kind == SongeulkkolApp.Kind.AI -> "AI로 만들기"
        else -> "만들기"
    }

    /** 고치는 동안은 AI 버튼을 숨기고 만들기 버튼을 「고치기 완료」로 바꾼다. 글자 하나만 쓰면 표본 이동도 막고, 「써 주세요」처럼 여러 글자면 둔다. */
    private fun applyMode() {
        val fixing = project.isFixing
        val moves = !fixing || session.samples.size > 1
        generateButton.text = generateLabel()
        previousButton.visibility = if (moves) View.VISIBLE else View.GONE
        nextButton.visibility = if (moves) View.VISIBLE else View.GONE
        aiButton?.visibility = if (fixing) View.GONE else View.VISIBLE
    }

    /** 글자 고치기를 시작·끝내고 돌아왔다. 세션이 바뀌었으므로 캔버스를 그 세션의 현재 글자로 다시 그린다. */
    private fun syncMode() {
        shownSession = session
        applyMode()
        redrawGeneration++
        refresh()
        requestRedraw()
    }

    override fun onStop() {
        super.onStop()
        // 백그라운드에서는 언제든 종료될 수 있다. 확정 콜백을 기다리지 않고 펜을 뗀 획을 먼저 저장한다.
        commitLifted()
        saveQueue.flush()
    }

    override fun onDestroy() {
        // 세션은 화면보다 오래 산다. 이 화면에서 시작한 획 상태를 끝내야 다시 열었을 때 버튼이 막혀 있지 않다.
        session.endStroke()
        // 고치던 글자를 마치지 않고 화면을 닫으면 원래 작성 세션으로 돌아간다(회전 같은 재생성은 유지).
        if (isFinishing && project.isFixing) project.endFix()
        progress?.dismiss()
        saveQueue.onStatus = null
        inkView.removeFinishedStrokesListener(this)
        super.onDestroy()
    }

    /**
     * 펜을 뗀 획은 Ink의 확정 원본으로 저장하는 것이 우선이다. 뒤로 가기는 진행 중 획을 버리고 확정 대기 획이
     * 들어올 때까지(최대 1초) 닫기를 미룬다. 그래도 오지 않으면 예비 점으로 저장하고 닫는다.
     */
    private val deferBack = object : OnBackPressedCallback(false) {
        override fun handleOnBackPressed() {
            // 기다리는 동안 다시 눌러도 바로 닫지 않는다.
            if (finishWhenSettled) return
            currentStroke?.let {
                currentStroke = null
                inkView.cancelStroke(it)
                pending.cancel(it)
            }
            if (pending.isEmpty) {
                isEnabled = false
                return finish()
            }
            finishWhenSettled = true
            inkView.postDelayed({
                if (!isFinishing) {
                    commitLifted()
                    finish()
                }
            }, 1000)
        }
    }
    private var finishWhenSettled = false

    /** 세션을 복원한 뒤 현재 표본을 다시 그린다. 그동안 입력을 막는다. */
    private fun restore() {
        setInputEnabled(false)
        project.restoreIfNeeded { result ->
            if (isDestroyed) return@restoreIfNeeded
            if (result.isFailure) {
                AlertDialog.Builder(this)
                    .setMessage("저장소를 열지 못했습니다.")
                    .setPositiveButton("다시 시도") { _, _ -> restore() }
                    .setCancelable(false)
                    .show()
                return@restoreIfNeeded
            }
            isRestored = true
            refresh()
            requestRedraw()
        }
    }

    /**
     * 창 크기가 바뀌어 칸이 옮겨졌다. 진행 중 획은 옛 칸 기준 문맥으로 고정돼 있으므로 버리고, 확정을 기다리는 획이
     * 모두 저장된 뒤에 저장소 기준으로 다시 그린다(옛 좌표의 획이 새 칸 위에 남거나 두 번 그려지지 않게).
     */
    private fun cellChanged() {
        if (!isRestored) return
        currentStroke?.let {
            currentStroke = null
            inkView.cancelStroke(it)
            pending.cancel(it)
        }
        setInputEnabled(false)
        if (pending.isEmpty) requestRedraw() else redrawWhenSettled = true
    }
    private var redrawWhenSettled = false

    /** 칸 크기가 정해진 뒤 현재 표본을 다시 그린다. 그때까지 입력을 막는다. */
    private fun requestRedraw() {
        setInputEnabled(false)
        needsRedraw = true
        canvasView.post {
            if (needsRedraw && !canvasView.cellRect.isEmpty && !isDestroyed) {
                needsRedraw = false
                redrawCurrentSample()
            }
        }
    }

    // 입력

    private fun onTouch(view: View, event: MotionEvent): Boolean {
        when (event.actionMasked) {
            // 손바닥이 먼저 닿아도 제스처를 놓지 않는다. 뒤이어 닿는 펜은 POINTER_DOWN으로 온다.
            MotionEvent.ACTION_DOWN, MotionEvent.ACTION_POINTER_DOWN -> {
                if (currentStroke == null && canInput && accepts(event.getToolType(event.actionIndex))) {
                    begin(view, event, event.getPointerId(event.actionIndex))
                }
            }
            MotionEvent.ACTION_MOVE -> currentStroke?.let {
                record(it, event, withHistory = true)
                inkView.addToStroke(event, currentPointer, it)
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_POINTER_UP -> currentStroke?.let {
                if (event.getPointerId(event.actionIndex) != currentPointer) return true
                // 손바닥 등으로 시스템이 취소한 포인터는 FLAG_CANCELED로 온다(API 33+).
                if (event.flags and MotionEvent.FLAG_CANCELED != 0) {
                    cancel(it, event)
                } else {
                    currentStroke = null
                    record(it, event, withHistory = true)
                    pending.lift(it)
                    inkView.finishStroke(event, currentPointer, it)
                }
            }
            MotionEvent.ACTION_CANCEL -> currentStroke?.let { cancel(it, event) }
        }
        return true
    }

    private fun accepts(tool: Int) =
        tool == MotionEvent.TOOL_TYPE_STYLUS || (acceptsFinger && tool != MotionEvent.TOOL_TYPE_ERASER)

    /** 펜 다운. 표본·칸을 고정하고 Ink 획을 시작한다. 잉크 색은 임시 역할이며 확정하면 다시 칠한다. */
    private fun begin(view: View, event: MotionEvent, pointerId: Int) {
        // 입력 이벤트를 프레임 단위로 묶지 않고 바로 받는다(Ink 권장).
        view.requestUnbufferedDispatch(event)
        val context = session.beginStroke(canvasView.cellRect, toolWidthPx.toDouble())
        currentPointer = pointerId
        currentStart = event.eventTime
        val id = inkView.startStroke(event, pointerId, brushes.getValue(context.role))
        pending.begin(id, context)
        record(id, event, withHistory = false)
        currentStroke = id
        deferBack.isEnabled = true
        setEditingEnabled(false)
    }

    /**
     * 예비 점 기록. 획을 잃을 때만 쓰는 값이라 Ink 규약을 추측해야 하는 기울기·방향각은 넣지 않는다.
     * 필압은 펜일 때만 넣는다(손가락·마우스의 값은 필압이 아니다).
     */
    private fun record(id: InProgressStrokeId, event: MotionEvent, withHistory: Boolean) {
        val i = event.findPointerIndex(currentPointer).takeIf { it >= 0 } ?: return
        val stylus = event.getToolType(i) == MotionEvent.TOOL_TYPE_STYLUS
        if (withHistory) {
            for (h in 0 until event.historySize) {
                val pressure = if (stylus) event.getHistoricalPressure(i, h) else null
                pending.append(id, InputPoint(event.getHistoricalX(i, h), event.getHistoricalY(i, h), event.getHistoricalEventTime(h) - currentStart, pressure, null, null))
            }
        }
        pending.append(id, InputPoint(event.getX(i), event.getY(i), event.eventTime - currentStart, if (stylus) event.getPressure(i) else null, null, null))
    }

    /** 취소된 획은 확정되지 않으므로 저장하지 않는다. 고정했던 문맥도 버린다. */
    private fun cancel(id: InProgressStrokeId, event: MotionEvent) {
        currentStroke = null
        inkView.cancelStroke(id, event)
        pending.cancel(id)
        endStrokeIfIdle()
    }

    /**
     * 펜을 뗐지만 Ink 확정을 기다리는 획을 예비 점으로 저장한다. 원본은 없으므로 복원은 공통 획으로 한다.
     * 실기기에서 이 경로가 실제로 쓰였는지 `logcat -s Songeulkkol`로 확인한다(개수만 남긴다).
     */
    private fun commitLifted() {
        var count = 0
        pending.commitLifted { context, points ->
            val committed = session.commit(context) { strokeId, order ->
                StrokeConverter.convert(points, context, strokeId, order, InputSource.ANDROID_MOTION_EVENT)
            }
            saveQueue.enqueue(committed.commands)
            count++
            committed.commit.stroke.strokeId
        }
        if (count > 0) {
            Log.i(LOG_TAG, "Ink 확정 전 예비 저장: ${count}획")
            showRoles()
        }
    }

    /** Ink가 확정 획을 넘긴다. 변환해 저장 큐에 넣고, 배경층으로 옮겨 그린다. */
    override fun onStrokesFinished(strokes: Map<InProgressStrokeId, Stroke>) {
        for ((id, stroke) in strokes) {
            // 표본이 바뀌기 전에 확정됐으므로 현재 표본의 획이다(획 중에는 표본 전환이 막혀 있다).
            when (val finished = pending.takeForInk(id) ?: continue) {
                is PendingStrokes.Finished.DrawOnly -> canvasView.add(finished.strokeId, stroke)
                is PendingStrokes.Finished.Commit -> {
                    val context = finished.context
                    val committed = session.commit(context) { strokeId, order ->
                        StrokeConverter.convert(InkStrokes.points(stroke.inputs), context, strokeId, order)
                    }
                    canvasView.add(committed.commit.stroke.strokeId, stroke)
                    val inputs = stroke.inputs
                    saveQueue.enqueue(committed.commands) { InkStrokes.nativeOriginal(inputs) }
                }
            }
        }
        inkView.removeFinishedStrokes(strokes.keys)
        showRoles()
        endStrokeIfIdle()
    }

    /** 확정을 기다리는 획이 없을 때만 획 상태를 끝낸다. 빠르게 이어 쓴 획의 문맥을 앞 획의 완료가 지우지 않게 한다. */
    private fun endStrokeIfIdle() {
        if (!pending.isEmpty || currentStroke != null) return
        session.endStroke()
        deferBack.isEnabled = false
        if (finishWhenSettled) return finish()
        if (redrawWhenSettled) {
            redrawWhenSettled = false
            return requestRedraw()
        }
        setEditingEnabled(canInput)
    }

    // 동작

    /** 세션은 쓰는 중 편집을 거부한다. 편집 버튼·막대는 펜 다운 때 막히므로 그 사이에 들어온 입력만 버린다. */
    private inline fun <T> unlessWriting(edit: () -> T): T? =
        try {
            edit()
        } catch (_: CaptureSessionException.StrokeInProgress) {
            null
        }

    /** 마지막 획을 되돌린다. 남은 획의 역할이 다시 나뉘면 재배정도 함께 저장한다. */
    private fun undo() {
        val commands = unlessWriting { session.undoLast() } ?: return
        canvasView.remove(commands.filterIsInstance<Command.UndoStroke>().map { it.strokeId })
        saveQueue.enqueue(commands)
        showRoles()
    }

    private fun rewrite() {
        val (commands, removed) = unlessWriting { session.rewriteSample() } ?: return
        canvasView.remove(removed)
        saveQueue.enqueue(commands)
        showRoles()
    }

    private fun setBoundaries(first: Int, second: Int) {
        unlessWriting { session.setBoundaries(first, second) }?.let(saveQueue::enqueue)
        showRoles()
    }

    /**
     * 음절을 마치며 모든 역할에 획이 있게 다시 나눈다. 역할이 바뀌었거나 경계가 애매하면 색·막대를 보여 주고 머문다.
     * 한 번 더 누르면 넘어간다.
     */
    private fun nextSample(force: Boolean) {
        try {
            if (!force) {
                session.completeSample()?.let { review ->
                    review.reassign?.let(saveQueue::enqueue)
                    showRoles()
                    val message = if (review.reassign != null) {
                        "역할을 다시 나눴어요. 색을 확인하고 다음 글자를 눌러 주세요."
                    } else {
                        "경계가 애매해요. 막대로 확인하고 다음 글자를 눌러 주세요."
                    }
                    Toast.makeText(this, message, Toast.LENGTH_SHORT).show()
                    return
                }
            }
            session.nextSample(force)
            redrawGeneration++
            refresh()
            requestRedraw()
        } catch (e: CaptureSessionException.RoleEmpty) {
            confirm("${roleNames[e.role]}으로 나눈 획이 없습니다. 다음 글자로 넘어갈까요?") { nextSample(force = true) }
        } catch (_: CaptureSessionException.NoMoreSamples) {
            prompt.text = "표본을 모두 작성했습니다"
        } catch (_: CaptureSessionException.StrokeInProgress) {
        }
    }

    private fun previousSample() {
        try {
            session.previousSample()
            redrawGeneration++
            refresh()
            requestRedraw()
        } catch (_: CaptureSessionException.NoMoreSamples) {
        } catch (_: CaptureSessionException.StrokeInProgress) {
        }
    }

    /**
     * 현재 표본의 저장된 획을 다시 그린다. 저장 대기 작업을 먼저 처리하므로 방금 쓴 획도 포함된다.
     * 원본 디코딩은 저장 스레드에서 끝내고 메인 스레드에는 완성된 획만 넘긴다.
     */
    private fun redrawCurrentSample() {
        val sample = session.currentSample
        // 앞선 복원 요청의 결과·재시도는 버린다. 칸 크기가 바뀌어 다시 그리면 옛 결과가 새 결과 위에 겹치기 때문이다.
        val generation = ++redrawGeneration
        canvasView.clear()
        // 아직 쓴 획이 없는 표본은 저장소를 읽을 필요가 없다.
        if (session.currentStrokeIds.isEmpty()) return setInputEnabled(true)
        setInputEnabled(false)
        val cell = canvasView.cellRect
        val brushes = brushes
        saveQueue.loadSample(sample.sampleId, transform = { saved ->
            saved.mapNotNull { InkStrokes.restore(it, cell, brushes.getValue(it.stroke.role)) }
        }) { result ->
            if (isDestroyed || generation != redrawGeneration) return@loadSample
            result
                .onSuccess { restored ->
                    for (r in restored) canvasView.add(r.strokeId, r.stroke, r.transform)
                    showRoles()
                    setInputEnabled(true)
                }
                .onFailure {
                    // 저장되지 않은 획이 있거나 저장소를 읽지 못했다. 빈 캔버스에 입력을 받지 않고 잠시 후 다시 그린다.
                    prompt.text = "저장을 기다리는 중…"
                    canvasView.postDelayed({
                        if (!isDestroyed && generation == redrawGeneration) {
                            refresh()
                            requestRedraw()
                        }
                    }, 1000)
                }
        }
    }

    // 표시

    private fun refresh() {
        val sample = session.currentSample
        val step = when {
            project.isFixing && session.samples.size > 1 -> "써 주세요 ${session.sampleIndex + 1}/${session.samples.size}"
            project.isFixing -> "고치기"
            else -> "${session.sampleIndex + 1}/${session.samples.size}" + sample.groupLabel?.let { " ($it)" }.orEmpty()
        }
        prompt.text = "$step  ${sample.character}"
        canvasView.ghost = sample.character.takeIf { RoleGuide.hasGhost(sample) }
        showRoles()
        if (!session.rolesFitBar) {
            Toast.makeText(this, "이전 방식으로 쓴 획이라 막대로 고칠 수 없어요. 고치려면 글자 다시 쓰기를 눌러 주세요.", Toast.LENGTH_LONG).show()
        }
    }

    /** 확정 획과 경계 막대를 세션의 현재 역할로 칠한다. */
    private fun showRoles() {
        val roles = session.currentRoles
        val colors = session.currentStrokeIds.zip(roles) { id, role -> id to roleColors.getValue(role) }.toMap()
        canvasView.recolor(colors::get)
        boundaryBar.show(roles, session.currentSample.layout.hasFinal, session.needsCheck)
    }

    private fun show(status: SaveQueue.Status) {
        var text = "저장 r${status.revision}"
        if (status.pending > 0) text += " · 대기 ${status.pending}"
        if (status.backlogged) text += " · 저장이 밀려 잠시 쓸 수 없어요"
        status.lastError?.let { text += " · $it" }
        saveStatus.text = text
        saveStatus.setTextColor(if (status.lastError == null && !status.backlogged) Color.GRAY else Color.RED)
        if (saveBacklogged != status.backlogged) {
            saveBacklogged = status.backlogged
            setInputEnabled(inputEnabled)
        }
    }

    /** 쓰던 획은 막지 않는다. 펜 다운에서만 [canInput]을 보고, 버튼은 획이 끝나면 다시 맞춘다. */
    private fun setInputEnabled(enabled: Boolean) {
        inputEnabled = enabled
        setEditingEnabled(canInput && !session.isStrokeActive)
    }

    /** 펜이 닿아 있거나 복원 중이면 편집 버튼·경계 막대와 함께 만들기도 막는다(펜 접촉 중 생성 유예). */
    private fun setEditingEnabled(enabled: Boolean) {
        editButtons.forEach { it.isEnabled = enabled }
        boundaryBar.isEnabled = enabled
        generateButton.isEnabled = enabled && !isGenerating
        aiButton?.isEnabled = enabled && !isGenerating
    }

    // 생성

    /**
     * 대기 중인 획을 모두 저장한 뒤 그 리비전으로 폰트를 만들어 미리보기로 넘어간다.
     * 생성 동안 입력을 막는다. 생성 중 획이 커밋되면 결과가 버려지기(`Superseded`) 때문이다.
     */
    private fun generate() {
        isGenerating = true
        setInputEnabled(false)
        // 생성 소요 시간 계측(Perfetto). 글자 내용은 남기지 않는다.
        val cookie = System.identityHashCode(this)
        Trace.beginAsyncSection("generate", cookie)
        saveQueue.generate(FONT_FAMILY) { result ->
            Trace.endAsyncSection("generate", cookie)
            isGenerating = false
            if (isDestroyed) return@generate
            setInputEnabled(true)
            result
                .onSuccess { font ->
                    (application as SongeulkkolApp).preview = font
                    startActivity(Intent(this, PreviewActivity::class.java).putExtra(PreviewActivity.EXTRA_FAMILY, FONT_FAMILY))
                }
                .onFailure(::showGenerationError)
        }
    }

    /**
     * AI 생성(TODO 0단계): 쓴 음절을 TTF로 만들어 기기 안 모델([DmFontGenerator])로 글자 이미지를 만들고, 폰트로 바꿔 미리보기로 넘어간다.
     * 입력을 막는 이유는 [generate]와 같다. 생성이 걸리는 동안(GPU 약 30초, GPU를 못 쓰는 기기는 몇 분) 경과 시간을 보여 준다.
     */
    private fun generateAi() {
        isGenerating = true
        setInputEnabled(false)
        progress = showProgress()
        val cookie = System.identityHashCode(this) + 1
        Trace.beginAsyncSection("generateAi", cookie)
        saveQueue.generateComposedSeg(
            AI_FONT_FAMILY,
            DmFontGenerator(applicationContext)::generate,
            SegModel(applicationContext, log = { Log.i(LOG_TAG, it) })::run,
        ) { result ->
            Trace.endAsyncSection("generateAi", cookie)
            isGenerating = false
            progress?.dismiss()
            progress = null
            if (isDestroyed) return@generateComposedSeg
            setInputEnabled(true)
            result
                .onSuccess { font ->
                    font.ai?.let { Log.i(LOG_TAG, "AI 폰트 ${it.mapped.length}자, ${"%.1f".format(it.seconds)}초") }
                    if (font.askSlots.isNotEmpty()) Log.i(LOG_TAG, "조각을 떼지 못한 슬롯 ${font.askSlots.size}개: ${font.askSlots}")
                    (application as SongeulkkolApp).preview = font
                    // 조각을 새로 맞춘 검수 글자를 보여 준다. 글자를 못 구하면 바로 미리보기로 간다.
                    saveQueue.reviewChars { chars ->
                        if (isDestroyed) return@reviewChars
                        val app = application as SongeulkkolApp
                        val screen = chars.getOrNull()?.takeIf { it.isNotEmpty() }
                        app.reviewChars = screen
                        startActivity(
                            Intent(this, if (screen != null) ReviewActivity::class.java else PreviewActivity::class.java)
                                .putExtra(PreviewActivity.EXTRA_FAMILY, AI_FONT_FAMILY)
                                .putExtra(SongeulkkolApp.EXTRA_PROJECT, kind.name),
                        )
                    }
                }
                .onFailure { showGenerationError(it, ai = true) }
        }
    }

    /**
     * 글자 고치기 완료: 다시 쓴 글자의 역할을 확인한 뒤 조합만 다시 해(AI 모델은 돌리지 않는다) 미리보기로 돌아간다.
     * 확인이 필요하면 [nextSample]처럼 색·막대를 보여 주고 머문다. 한 번 더 누르면 넘어간다.
     */
    private fun finishFix(force: Boolean) {
        try {
            if (!force) {
                session.completeSample()?.let { review ->
                    review.reassign?.let(saveQueue::enqueue)
                    showRoles()
                    Toast.makeText(this, "역할을 확인하고 고치기 완료를 다시 눌러 주세요.", Toast.LENGTH_SHORT).show()
                    return
                }
                // 「써 주세요」처럼 여러 글자를 받을 때 지금 글자를 안 썼으면 건너뛰는 것이다. 하나도 안 썼으면 다시 만들 이유가 없다.
                if (session.currentRoles.isEmpty() && session.samples.size > 1) {
                    if (session.writtenSamples.isEmpty()) {
                        Toast.makeText(this, "써 주세요 목록에서 한 글자 이상 써 주세요.", Toast.LENGTH_SHORT).show()
                        return
                    }
                    return confirm("‘${session.currentSample.character}’은 쓰지 않았어요. 건너뛰고 완료할까요?") { finishFix(force = true) }
                }
                session.currentSample.roles.firstOrNull { it !in session.currentRoles }?.let {
                    if (session.currentRoles.isEmpty()) {
                        Toast.makeText(this, "고칠 글자를 써 주세요.", Toast.LENGTH_SHORT).show()
                        return
                    }
                    return confirm("${roleNames[it]}으로 나눈 획이 없습니다. 이 역할은 그대로 두고 고칠까요?") { finishFix(force = true) }
                }
            }
            // 「이전 글자」로 옮겨 다니며 쓴 글자도 역할을 다시 나눠 저장한 뒤 조합한다(건너뛰기 확인으로 force가 와도 거친다).
            session.completeOthers().forEach(saveQueue::enqueue)
        } catch (_: CaptureSessionException.StrokeInProgress) {
            return
        }
        rebuildAfterFix()
    }

    private fun rebuildAfterFix() {
        // 쓴 글자만 바뀐다(여러 글자를 받았어도 건너뛴 글자는 그대로 비어 있다). 안 썼으면 지금 글자로 본다.
        val fixed = session.writtenSamples.ifEmpty { listOf(session.currentSample) }
        isGenerating = true
        setInputEnabled(false)
        progress = showProgress()
        val cookie = System.identityHashCode(this) + 2
        Trace.beginAsyncSection("rebuildComposed", cookie)
        saveQueue.rebuildComposed(AI_FONT_FAMILY) { result ->
            Trace.endAsyncSection("rebuildComposed", cookie)
            isGenerating = false
            progress?.dismiss()
            progress = null
            if (isDestroyed) return@rebuildComposed
            setInputEnabled(true)
            result
                .onSuccess { font ->
                    (application as SongeulkkolApp).preview = font
                    // 바뀐 글자 중 대표만 미리보기에서 따로 보여 준다(고친 글자 + 슬롯을 함께 쓰는 글자).
                    val affected = fixed.flatMap { affectedGlyphs(it.syllable)?.samples.orEmpty() }.distinct().take(MAX_CHANGED_SHOWN)
                    val changed = fixed.joinToString("") { it.character } + affected.joinToString("") { String(Character.toChars(it.toInt())) }
                    project.endFix()
                    startActivity(
                        Intent(this, PreviewActivity::class.java)
                            .putExtra(PreviewActivity.EXTRA_FAMILY, AI_FONT_FAMILY)
                            .putExtra(SongeulkkolApp.EXTRA_PROJECT, kind.name)
                            .putExtra(PreviewActivity.EXTRA_CHANGED, changed),
                    )
                }
                .onFailure { showFixError(it) }
        }
    }

    /** 고치기 재생성이 실패하면 이전 정상 폰트가 그대로 남는다. 다시 시도하거나 취소한다. */
    private fun showFixError(error: Throwable) {
        val message = when (error) {
            is BridgeException.Superseded -> "만드는 동안 작성 내용이 바뀌었어요. 다시 만들어 주세요."
            is SaveQueueException.PendingCommands -> "저장하지 못한 획이 있어 만들 수 없어요. 위 저장 상태를 확인해 주세요."
            is BridgeException.Font -> "폰트를 만들지 못했어요. (${error.detail})"
            is SaveQueueException.StoreUnavailable -> "저장소를 열지 못해 만들 수 없어요."
            else -> "폰트를 만들지 못했어요. (${error.javaClass.simpleName}) 이전 폰트는 그대로예요."
        }
        AlertDialog.Builder(this)
            .setMessage(message)
            .setNegativeButton("취소", null)
            .setPositiveButton("다시 만들기") { _, _ -> rebuildAfterFix() }
            .show()
    }

    /** 닫을 수 없는 진행 표시. 1초마다 경과 시간을 고친다. */
    private fun showProgress(): AlertDialog {
        val started = System.currentTimeMillis()
        val text = TextView(this).apply { textSize = 16f }
        val pad = (24 * resources.displayMetrics.density).toInt()
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(pad, pad, pad, pad)
            addView(ProgressBar(this@CaptureActivity))
            addView(text)
        }
        val dialog = AlertDialog.Builder(this).setView(content).setCancelable(false).show()
        val tick = object : Runnable {
            override fun run() {
                if (!dialog.isShowing) return
                text.text = "AI가 글자를 만드는 중… ${(System.currentTimeMillis() - started) / 1000}초"
                text.postDelayed(this, 1000)
            }
        }
        tick.run()
        return dialog
    }

    private fun showGenerationError(error: Throwable, ai: Boolean = false) {
        val (message, retry) = when (error) {
            is BridgeException.NothingToGenerate ->
                (if (ai) "아직 쓴 글자가 없어요. 참고 글자를 먼저 써 주세요." else "아직 만들 수 있는 글자가 없어요. 한 글자의 모든 자모를 써 주세요.") to false
            is BridgeException.Superseded -> "만드는 동안 작성 내용이 바뀌었어요. 다시 만들어 주세요." to true
            // 생성 전에 대기열을 비우므로, 남아 있다면 저장이 실패하고 있다는 뜻이다.
            is SaveQueueException.PendingCommands -> "저장하지 못한 획이 있어 만들 수 없어요. 위 저장 상태를 확인해 주세요." to true
            is BridgeException.Font -> "폰트를 만들지 못했어요. (${error.detail})" to true
            is SaveQueueException.StoreUnavailable -> "저장소를 열지 못해 만들 수 없어요." to true
            // 모델을 넣지 않고 빌드했다(scripts/bundle_dm_models.sh).
            is DmFontGenerator.ModelMissing -> "AI 모델 파일이 없어 만들 수 없어요. (${error.message})" to false
            is BridgeException.AiResponse -> "AI가 만든 글자를 읽지 못했어요. (${error.detail})" to true
            is OutOfMemoryError -> "메모리가 부족해 AI 글자를 만들지 못했어요. 다른 앱을 닫고 다시 시도해 주세요." to true
            else -> "폰트를 만들지 못했어요. (${error.javaClass.simpleName})" to true
        }
        val dialog = AlertDialog.Builder(this).setMessage(message)
        if (retry) {
            dialog.setNegativeButton("취소", null).setPositiveButton("다시 만들기") { _, _ -> if (ai) generateAi() else generate() }
        } else {
            dialog.setPositiveButton("확인", null)
        }
        dialog.show()
    }

    private fun confirm(message: String, onConfirm: () -> Unit) {
        AlertDialog.Builder(this)
            .setMessage(message)
            .setNegativeButton("취소", null)
            .setPositiveButton("넘어가기") { _, _ -> onConfirm() }
            .show()
    }
}
