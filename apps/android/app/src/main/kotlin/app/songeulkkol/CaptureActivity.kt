package app.songeulkkol

import android.content.Intent
import android.content.pm.ApplicationInfo
import android.graphics.Color
import android.os.Bundle
import android.os.Trace
import android.util.Log
import android.view.Choreographer
import android.view.Gravity
import android.view.SurfaceView
import android.view.ViewGroup
import android.view.MotionEvent
import android.view.View
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.ink.brush.Brush
import androidx.ink.authoring.InProgressStrokeId
import androidx.ink.authoring.InProgressStrokesFinishedListener
import androidx.ink.authoring.InProgressStrokesView
import androidx.ink.strokes.Stroke
import app.songeulkkol.capture.CaptureSession
import app.songeulkkol.capture.CaptureSessionException
import app.songeulkkol.capture.InkBitmaps
import app.songeulkkol.capture.InkStrokes
import app.songeulkkol.capture.InputPoint
import app.songeulkkol.capture.PendingStrokes
import app.songeulkkol.capture.Progress
import app.songeulkkol.capture.RoleGuide
import app.songeulkkol.capture.SaveQueue
import app.songeulkkol.capture.SaveQueueException
import app.songeulkkol.capture.Stage
import app.songeulkkol.capture.StrokeConverter
import app.songeulkkol.ui.GeneratingOverlay
import app.songeulkkol.ui.PaperStrip
import app.songeulkkol.ui.Theme
import app.songeulkkol.ui.Toolbar
import app.songeulkkol.ui.dp
import app.songeulkkol.ui.enabledLook
import app.songeulkkol.ui.isTablet
import app.songeulkkol.ui.label
import app.songeulkkol.ui.outlineButton
import app.songeulkkol.ui.roundRect
import app.songeulkkol.ui.primaryButton
import app.songeulkkol.ui.showRenameDialog
import app.songeulkkol.ui.showTopDialog
import app.songeulkkol.ui.squareButton
import app.songeulkkol.ui.titleBlock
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
        /** 원고지 줄 썸네일: 한 변 픽셀, 캐시 칸 수, 지금 칸에서 읽는 범위, 모으는 시간, 읽기 실패 뒤 재시도 간격. */
        const val THUMB_PX = 128
        const val THUMB_CACHE = 24
        const val THUMB_RANGE = 6
        const val THUMB_DELAY_MS = 120L
        const val THUMB_RETRY_MS = 1000L
        const val THUMB_RETRIES = 5
        /** 글씨체 이름을 못 찾을 때만 쓴다. */
        const val AI_FONT_FAMILY = "손글꼴 AI"
        const val LOG_TAG = "Songeulkkol"
        /** 고친 뒤 미리보기에서 따로 보여 주는 영향받은 글자 수 상한(브리지 `affected_glyphs`의 대표 수와 같다). */
        const val MAX_CHANGED_SHOWN = 8
        /**
         * 분할 모델 판 조각 고르기 설정(`docs/PIECE_QUALITY_PLAN.md` 14절, 라벨 250개로 정함): 슬롯마다 후보 10개, 원래 IoU 일치도,
         * 임계값은 불량률 상한 15%에서 고른 값(거의 거르지 않는다), 후보 1개 슬롯도 쓴다.
         */
        val roleColors = mapOf(Role.L to Theme.ROLE_L, Role.V to Theme.ROLE_V, Role.T to Theme.ROLE_T)
        val roleNames = mapOf(Role.L to "초성", Role.V to "중성", Role.T to "종성")
        /** 칸 확대 배율 단계(1.0 = 16mm). */
        val CELL_SCALES = floatArrayOf(0.75f, 1f, 1.25f, 1.5f, 2f)
        const val DEFAULT_SCALE_INDEX = 1
        const val PREFS = "ui"
        const val PREF_SCALE = "cellScaleIndex"
        /** 펜을 뗀 뒤 Ink 확정을 기다리는 최대 시간. 정상이면 수십 ms 안에 온다. */
        const val INK_CONFIRM_TIMEOUT_MS = 1500L
        val AI_STEPS = listOf("쓰신 글자 읽기", "글자 모양 만들기", "조각 맞추기", "검수할 글자 고르기")
    }

    /** 열 프로젝트: 글씨체 ID. */
    private val key by lazy { intent.getStringExtra(SongeulkkolApp.EXTRA_PROJECT) ?: FontLibrary.LEGACY_ID }
    private val project get() = (application as SongeulkkolApp).project(key)
    private val session get() = project.session
    private val saveQueue get() = project.saveQueue

    private lateinit var canvasView: CaptureCanvasView
    private lateinit var inkView: InProgressStrokesView
    private lateinit var titleView: TextView
    private lateinit var subView: TextView
    private lateinit var fixInfo: TextView
    private lateinit var emptyHint: TextView
    private lateinit var strip: PaperStrip
    private lateinit var root: FrameLayout
    private lateinit var scaleLabel: TextView
    private lateinit var scaleMinus: Button
    private lateinit var scalePlus: Button
    private var scaleIndex = DEFAULT_SCALE_INDEX
    /** 저장 상태 문구와 문제 여부. 부제에 붙인다. */
    private var saveNote = "자동 저장됨"
    private var saveProblem = false
    private lateinit var boundaryBar: BoundaryBarView
    private val editButtons = mutableListOf<Button>()
    private lateinit var generateButton: Button
    private lateinit var previousButton: Button
    private lateinit var nextButton: Button
    /** 화면이 보여 주는 모드. 미리보기에서 글자 고치기를 시작하고 돌아오면 [syncMode]가 바뀐 세션으로 다시 맞춘다(연달아 고쳐 모드는 같아도 세션이 다르면 맞춘다). */
    private var shownSession: CaptureSession? = null
    private var overlay: GeneratingOverlay? = null

    /** 새 획의 브러시 폭. 칸이 커진 만큼 함께 키워야 칸 대비 굵기가 같다(AI 입력·폰트 굵기 유지). */
    private val toolWidthPx get() = TOOL_WIDTH_DP * resources.displayMetrics.density * canvasView.effectiveScale
    private var brushCache: Pair<Float, Map<Role, Brush>>? = null
    /** 역할별 브러시. 같은 폭이면 펜 다운마다 새로 만들지 않는다. */
    private val brushes: Map<Role, Brush>
        get() {
            val width = toolWidthPx
            brushCache?.takeIf { it.first == width }?.let { return it.second }
            return roleColors.mapValues { (_, color) -> InkStrokes.brush(color, width) }.also { brushCache = width to it }
        }

    /**
     * Ink 확정이 안 오는 원인을 찾으려는 추적 로그(디버그 빌드만, 태그 `InkTrace`). 동작은 바꾸지 않는다.
     * 호출마다 획 ID·이벤트·포인터를 남기고, 확정(`onStrokesFinished`)과 짝지어 어느 획이 안 돌아오는지 본다.
     * `adb logcat -s InkTrace Songeulkkol`.
     */
    private fun trace(message: String) {
        if (applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0) Log.i("InkTrace", message)
    }

    private fun tag(id: InProgressStrokeId) = Integer.toHexString(id.hashCode())

    /** Ink가 아직 쥐고 있는 획 수(`InProgressStrokesView.inProgressStrokeCounter`)와 우리 쪽 대기 수. */
    private fun inkState(): String {
        // Espresso의 CountingIdlingResource라 컴파일 경로에 없다. 로그용이므로 리플렉션으로만 읽는다.
        val counter = runCatching { inkView.javaClass.getMethod("getInProgressStrokeCounter").invoke(inkView) }.getOrNull()
        val idle = counter?.let { runCatching { it.javaClass.getMethod("isIdleNow").invoke(it) }.getOrNull() }
        return "inkIdle=$idle pendingEmpty=${pending.isEmpty} currentStroke=${currentStroke?.let(::tag)}"
    }

    /** 추적용: 마지막으로 프레임 콜백이 온 시각(ms)과 콜백 간 최대 간격. Ink 핸드오프는 프레임 콜백 5번을 기다린다. */
    private var lastFrameMs = 0L
    private var maxFrameGapMs = 0L
    private var frameTracing = false
    private val frameTracer = object : Choreographer.FrameCallback {
        override fun doFrame(frameTimeNanos: Long) {
            val now = frameTimeNanos / 1_000_000
            if (lastFrameMs != 0L) {
                val gap = now - lastFrameMs
                maxFrameGapMs = maxOf(maxFrameGapMs, gap)
                // 100ms 넘게 프레임이 끊겼으면 그때만 남긴다.
                if (gap > 100) trace("프레임 끊김 ${gap}ms ${inkState()}")
            }
            lastFrameMs = now
            if (frameTracing) Choreographer.getInstance().postFrameCallback(this)
        }
    }

    /** Ink 안의 SurfaceView를 찾는다. 핸드오프 중에는 화면 밖(너비×2)으로 옮겨진다. */
    private fun inkSurface(): SurfaceView? {
        fun find(v: View): SurfaceView? {
            if (v is SurfaceView) return v
            if (v is ViewGroup) for (i in 0 until v.childCount) find(v.getChildAt(i))?.let { return it }
            return null
        }
        return find(inkView)
    }

    private fun surfaceState(): String {
        val s = inkSurface() ?: return "surface=none"
        return "surfaceTranslation=(${s.translationX.toInt()},${s.translationY.toInt()}) surfaceSize=${s.width}x${s.height} visible=${s.visibility} valid=${s.holder.surface.isValid}"
    }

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

    /** 원고지 줄 썸네일. 지금 칸은 역할 색이라 칸을 옮기면 잉크색으로 다시 읽는다. */
    private val thumbs = android.util.LruCache<String, android.graphics.Bitmap>(THUMB_CACHE)
    private val thumbLoading = HashSet<String>()
    private val thumbVersion = HashMap<String, Int>()
    private var thumbColored: String? = null
    private var thumbsScheduled = false
    private var thumbFailures = 0
    /** 세션 복원 전에는 칸 크기가 바뀌어도 다시 그리지 않는다(입력이 복원 전에 열리지 않게). */
    private var isRestored = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val tablet = isTablet
        fontName = (application as SongeulkkolApp).library[key]?.name
        scaleIndex = getSharedPreferences(PREFS, MODE_PRIVATE).getInt(PREF_SCALE, DEFAULT_SCALE_INDEX).coerceIn(CELL_SCALES.indices)

        canvasView = CaptureCanvasView(this).apply {
            scale = CELL_SCALES[scaleIndex]
            onCellChanged = ::cellChanged
        }
        inkView = InProgressStrokesView(this).apply {
            addFinishedStrokesListener(this@CaptureActivity)
            setOnTouchListener(::onTouch)
        }
        boundaryBar = BoundaryBarView(this, roleColors).apply { onBoundaries = ::setBoundaries }

        // 누를 수 있는 요소는 모두 위쪽(도구줄·원고지 줄)에 둔다. 아래쪽은 쓰는 손바닥이 닿는다.
        val back = squareButton("‹") { onBackPressedDispatcher.onBackPressed() }
        val undoButton = outlineButton("되돌리기") { undo() }
        val rewriteButton = outlineButton(if (tablet) "글자 지우기" else "지우기") { rewrite() }
        previousButton = outlineButton("‹\n이전", 74, 15f) { previousSample() }.apply { layoutParams = LinearLayout.LayoutParams(dp(if (tablet) 72 else 48), dp(74)); setPadding(0, 0, 0, 0) }
        nextButton = outlineButton("›\n다음", 74, 15f) { nextSample(force = false) }.apply { layoutParams = LinearLayout.LayoutParams(dp(if (tablet) 72 else 48), dp(74)); setPadding(0, 0, 0, 0) }
        scaleMinus = squareButton("−", if (tablet) 36 else 40, 18f) { stepScale(-1) }
        scalePlus = squareButton("+", if (tablet) 36 else 40, 18f) { stepScale(1) }
        scaleLabel = label("", 14f, Theme.INK).apply { minWidth = dp(52); gravity = Gravity.CENTER }
        editButtons += listOf(undoButton, rewriteButton, previousButton, nextButton, scaleMinus, scalePlus)
        generateButton = primaryButton(generateLabel()) { if (project.isFixing) finishFix(force = false) else confirmGenerateAi() }

        val (titleBox, title, sub) = titleBlock(titleText(), "")
        titleView = title
        // 제목을 누르면 이름을 바꾼다(고치는 동안은 제목이 「다시 쓰기」라 바꾸지 않는다).
        titleBox.setOnClickListener { if (!project.isFixing) renameFont() }
        subView = sub!!
        val scaleControls = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            addView(label(if (tablet) "칸 크기" else "칸", if (tablet) 13f else 12f, Theme.SUB).apply { setPadding(0, 0, dp(6), 0) })
            addView(scaleMinus)
            addView(scaleLabel)
            addView(scalePlus)
        }
        val toolbar = Toolbar(this)
        if (tablet) {
            toolbar.row(72, listOf(back, titleBox), listOf(undoButton, rewriteButton, generateButton), divider = true)
        } else {
            toolbar.row(60, listOf(back, titleBox), listOf(generateButton))
            toolbar.row(56, listOf(undoButton, rewriteButton), listOf(scaleControls), divider = true)
        }

        fixInfo = label("", if (tablet) 14f else 12f, Theme.INK).apply { visibility = View.GONE }
        emptyHint = label("쓰면 획이 여기에 나타나요", 14f, Theme.FAINT).apply {
            gravity = Gravity.CENTER
            background = roundRect(Color.TRANSPARENT, 6f, Theme.OUTLINE)
        }
        fun legend(color: Int, name: String) = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            addView(View(context).apply { background = roundRect(color, 3f) }, LinearLayout.LayoutParams(dp(10), dp(10)).apply { marginEnd = dp(6) })
            addView(label(name, 13f, Theme.SUB))
        }
        val barHeight = dp(44)
        val info = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(if (tablet) 24 else 12), dp(16), dp(if (tablet) 24 else 12), 0)
            addView(fixInfo, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(10) })
            if (tablet) {
                addView(
                    LinearLayout(context).apply {
                        gravity = Gravity.CENTER_VERTICAL
                        addView(label("획 나누기 · 손잡이를 끌어 고치세요", 13f, Theme.SUB), LinearLayout.LayoutParams(0, -2, 1f))
                        addView(legend(Theme.ROLE_L, "초성"), LinearLayout.LayoutParams(-2, -2).apply { marginStart = dp(16) })
                        addView(legend(Theme.ROLE_V, "중성"), LinearLayout.LayoutParams(-2, -2).apply { marginStart = dp(16) })
                        addView(legend(Theme.ROLE_T, "종성"), LinearLayout.LayoutParams(-2, -2).apply { marginStart = dp(16) })
                        addView(View(context).apply { setBackgroundColor(Theme.LINE) }, LinearLayout.LayoutParams(1, dp(20)).apply { marginStart = dp(16); marginEnd = dp(16) })
                        // 같은 컨트롤을 두 곳에 둘 수 없다: 폰은 도구줄 둘째 줄, 태블릿은 이 줄.
                        addView(scaleControls)
                    },
                    LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(10) },
                )
            }
            addView(
                FrameLayout(context).apply {
                    addView(boundaryBar, FrameLayout.LayoutParams(-1, barHeight))
                    addView(emptyHint, FrameLayout.LayoutParams(-1, barHeight))
                },
                LinearLayout.LayoutParams(-1, barHeight),
            )
        }
        strip = PaperStrip(this)
        val stripRow = LinearLayout(this).apply {
            gravity = Gravity.CENTER
            setPadding(dp(if (tablet) 16 else 12), dp(if (tablet) 24 else 16), dp(if (tablet) 16 else 12), 0)
            val w = dp(if (tablet) 72 else 48)
            addView(previousButton, LinearLayout.LayoutParams(w, dp(74)).apply { marginEnd = dp(8) })
            addView(strip, LinearLayout.LayoutParams(0, -2, 1f))
            addView(nextButton, LinearLayout.LayoutParams(w, dp(74)).apply { marginStart = dp(8) })
        }
        val guide = label(if (tablet) "가운데 빨간 칸에 쓰세요 · 이전/다음을 누르면 글자가 가운데로 옮겨 와요" else "가운데 빨간 칸에 쓰세요", if (tablet) 13f else 12f, Theme.SUB).apply {
            gravity = Gravity.CENTER
            setPadding(dp(12), dp(12), dp(12), dp(8))
        }
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Theme.BG)
            padForSystemBars()
            addView(toolbar, LinearLayout.LayoutParams(-1, -2))
            addView(info, LinearLayout.LayoutParams(-1, -2))
            addView(stripRow, LinearLayout.LayoutParams(-1, -2))
            addView(guide, LinearLayout.LayoutParams(-1, -2))
            // 캔버스는 칸보다 넓다. 칸 밖으로 나간 획도 자르지 않고 기록한다.
            addView(
                FrameLayout(this@CaptureActivity).apply {
                    addView(canvasView)
                    addView(inkView)
                },
                LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f),
            )
        }
        root = FrameLayout(this).apply { addView(content, FrameLayout.LayoutParams(-1, -1)) }
        setContentView(root)
        // 「AI로 만들기」를 누르면 바로 광고를 보여 줄 수 있게 미리 불러 둔다.
        (application as SongeulkkolApp).ads.preload()
        saveQueue.onStatus = ::show
        // 나중에 등록한 것이 먼저 받는다: 획을 쓰는 중(deferBack)·생성 중(blockBack)이 다시 쓰기 확인보다 앞선다.
        onBackPressedDispatcher.addCallback(this, fixBack)
        onBackPressedDispatcher.addCallback(this, deferBack)
        onBackPressedDispatcher.addCallback(this, blockBack)
        shownSession = session
        applyMode()
        refresh()
        updateScale()
        restore()
    }

    /** 칸 크기를 한 단계 바꾼다. 칸이 바뀌면 [cellChanged]가 저장된 획을 새 칸에 맞춰 다시 그린다(입력은 그동안 막힌다). */
    private fun stepScale(delta: Int) {
        val next = (scaleIndex + delta).coerceIn(CELL_SCALES.indices)
        if (next == scaleIndex) return
        scaleIndex = next
        getSharedPreferences(PREFS, MODE_PRIVATE).edit().putInt(PREF_SCALE, next).apply()
        canvasView.scale = CELL_SCALES[next]
        updateScale()
    }

    private fun updateScale() {
        scaleLabel.text = "${(CaptureCanvasView.CELL_MM * CELL_SCALES[scaleIndex]).toInt()}mm"
        scaleMinus.alpha = if (scaleIndex > 0) 1f else 0.4f
        scalePlus.alpha = if (scaleIndex < CELL_SCALES.lastIndex) 1f else 0.4f
    }

    override fun onStart() {
        super.onStart()
        if (applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0) {
            lastFrameMs = 0L
            frameTracing = true
            Choreographer.getInstance().postFrameCallback(frameTracer)
        }
        if (isRestored && shownSession !== session) syncMode()
    }

    /** 만드는 폰트의 내부 이름. 글씨체마다 달라야 같은 기기에 여러 개를 설치해도 겹치지 않는다. */
    private val fontFamily: String get() = fontName ?: AI_FONT_FAMILY

    /** 글씨체 이름. 저장 상태가 바뀔 때마다 목록을 다시 읽지 않도록 한 번 읽어 두고, 이름을 바꿀 때만 갱신한다. */
    private var fontName: String? = null

    private fun renameFont() {
        val app = application as SongeulkkolApp
        val current = fontName ?: return
        showRenameDialog(current, FontLibrary.MAX_NAME) { name ->
            app.renameFont(key, name)
            fontName = name
            titleView.text = titleText()
        }
    }

    private fun titleText() = if (project.isFixing) "다시 쓰기" else fontName ?: "새 글씨체"

    /** 생성 중(오버레이)에는 뒤로 가기를 막는다. */
    private val blockBack = object : OnBackPressedCallback(false) {
        override fun handleOnBackPressed() {}
    }

    private fun generateLabel() = if (project.isFixing) "고치기 완료" else "AI로 만들기"

    /** 고치는 동안은 AI 버튼을 숨기고 만들기 버튼을 「고치기 완료」로 바꾼다. 글자 하나만 쓰면 표본 이동도 막고, 「써 주세요」처럼 여러 글자면 둔다. */
    private fun applyMode() {
        val fixing = project.isFixing
        fixBack.isEnabled = fixing
        val moves = !fixing || session.samples.size > 1
        generateButton.text = generateLabel()
        titleView.text = titleText()
        previousButton.visibility = if (moves) View.VISIBLE else View.GONE
        nextButton.visibility = if (moves) View.VISIBLE else View.GONE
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
        frameTracing = false
        Choreographer.getInstance().removeFrameCallback(frameTracer)
        // 백그라운드에서는 언제든 종료될 수 있다. 확정 콜백을 기다리지 않고 펜을 뗀 획을 먼저 저장한다.
        commitLifted()
        saveQueue.flush()
    }

    /** 홈 카드의 진행 막대용. 홈이 다시 보이기(onResume) 전에 갱신해야 해서 onStop이 아니라 onPause에서 한다. 고치는 중에는 세지 않는다. */
    override fun onPause() {
        super.onPause()
        if (!project.isFixing) {
            val written = session.writtenSamples.size
            (application as SongeulkkolApp).library.update(key) { it.copy(written = written) }
        }
    }

    override fun onDestroy() {
        // 세션은 화면보다 오래 산다. 이 화면에서 시작한 획 상태를 끝내야 다시 열었을 때 버튼이 막혀 있지 않다.
        inkView.removeCallbacks(confirmWatchdog)
        session.endStroke()
        // 다시 쓰던 글자는 화면을 닫아도 남긴다: 목록은 저장소에 있어서 홈 카드로 다시 들어오면 이어 쓴다(`Progress.fix`).
        aiGate?.onDestroy()
        hideGenerating()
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

    /** 다시 쓰는 중 뒤로 가면 나갈 방법을 묻는다: 계속 쓰기 / 나중에 이어서(목록이 남는다) / 다시 쓰기 취소(폰트는 그대로). */
    private val fixBack = object : OnBackPressedCallback(false) {
        override fun handleOnBackPressed() {
            android.app.AlertDialog.Builder(this@CaptureActivity)
                .setTitle("다시 쓰기")
                .setMessage("나중에 이어서 쓸 수 있어요. 그만두면 지금까지 쓴 글자는 남고, 폰트는 이전 그대로예요.")
                .setNegativeButton("계속 쓰기", null)
                .setNeutralButton("나중에 이어서") { _, _ -> leaveFix() }
                .setPositiveButton("다시 쓰기 취소") { _, _ -> cancelFix() }
                .show()
        }
    }

    private fun leaveFix() {
        fixBack.isEnabled = false
        onBackPressedDispatcher.onBackPressed()
    }

    /** 다시 쓰기를 그만둔다. 이미 만든 폰트가 있으면 완성 상태로, 없으면 작성 상태로 돌아간다. */
    private fun cancelFix() {
        project.cancelFix((application as SongeulkkolApp).library[key]?.isDone == true)
        leaveFix()
    }

    /** 세션을 복원한 뒤 현재 표본을 다시 그린다. 그동안 입력을 막는다. */
    private fun restore() {
        setInputEnabled(false)
        project.restoreIfNeeded { result ->
            if (isDestroyed) return@restoreIfNeeded
            if (result.isFailure) {
                showTopDialog("저장소를 열지 못했습니다.", positive = "다시 시도") { restore() }.setCancelable(false)
                return@restoreIfNeeded
            }
            isRestored = true
            // 다시 쓰기 도중 종료됐다면 복원이 세션을 다시 쓰기 세션으로 바꿨으므로 화면도 그 모드로 맞춘다(버튼·제목·뒤로 가기 확인).
            if (shownSession !== session) syncMode() else {
                refresh()
                requestRedraw()
            }
            resumeInterruptedWork()
        }
    }

    /**
     * 앱이 종료되기 전에 하던 일을 이어 한다. 생성 중이었으면 다시 생성하고(광고를 끝까지 봤으면 광고 없이), 고치기 조합 중이었으면
     * 조합을 다시 한다. 한 번만 하려고 시작 전에 저장된 단계를 되돌려 놓는다.
     */
    private fun resumeInterruptedWork() {
        // 앱을 다시 켠 뒤 한 번만 이어 한다: 회전처럼 화면만 다시 만들어질 때는 저장된 단계가 같아도 생성·조합을 또 돌리지 않는다.
        val saved = project.takeResumable() ?: return
        if (saved.stage == Stage.WRITING && saved.adEarned) rewardCredit = true
        if (isGenerating) return
        when (saved.stage) {
            Stage.GENERATING -> {
                // 광고가 준비되지 않아 시작하지 못해도 다음에 또 자동으로 시작하지 않도록 먼저 되돌려 둔다.
                rewardCredit = saved.adEarned
                project.setProgress(Progress(Stage.WRITING, adEarned = saved.adEarned))
                startAiWithAd()
            }
            Stage.FINISHING -> if (project.isFixing) rebuildAfterFix()
            else -> Unit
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
                } else {
                    trace("DOWN 무시 current=${currentStroke?.let(::tag)} canInput=$canInput tool=${event.getToolType(event.actionIndex)} ${inkState()}")
                }
            }
            MotionEvent.ACTION_MOVE -> currentStroke?.let {
                record(it, event, withHistory = true)
                inkView.addToStroke(event, currentPointer, it)
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_POINTER_UP -> currentStroke?.let {
                if (event.getPointerId(event.actionIndex) != currentPointer) {
                    trace("UP 다른 포인터 무시 id=${tag(it)} eventPointer=${event.getPointerId(event.actionIndex)} current=$currentPointer")
                    return true
                }
                // 손바닥 등으로 시스템이 취소한 포인터는 FLAG_CANCELED로 온다(API 33+).
                if (event.flags and MotionEvent.FLAG_CANCELED != 0) {
                    trace("UP이 취소 플래그 id=${tag(it)}")
                    cancel(it, event)
                } else {
                    currentStroke = null
                    record(it, event, withHistory = true)
                    pending.lift(it)
                    trace("finishStroke id=${tag(it)} action=${event.actionMasked} t=${event.eventTime} ${surfaceState()}")
                    inkView.finishStroke(event, currentPointer, it)
                    inkView.removeCallbacks(confirmWatchdog)
                    inkView.postDelayed(confirmWatchdog, INK_CONFIRM_TIMEOUT_MS)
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
        trace("startStroke id=${tag(id)} pointer=$pointerId tool=${event.getToolType(event.actionIndex)} t=${event.eventTime} ${inkState()}")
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
        trace("cancelStroke id=${tag(id)} action=${event.actionMasked} ${inkState()}")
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

    /**
     * 펜을 뗀 뒤 Ink 확정이 [INK_CONFIRM_TIMEOUT_MS] 안에 오지 않으면, 이미 모은 점으로 먼저 저장하고 기다리기를 그만둔다. 확정을
     * 기다리는 동안은 편집·입력이 막혀 있어서, 확정이 끝내 안 오면 화면이 영영 멈춘다(기기에서 본 증상). 저장한 획은 저장소에서 다시 그린다.
     */
    private val confirmWatchdog = Runnable {
        if (isDestroyed) return@Runnable
        // 확정이 안 온 채 1.5초가 지났다. 버리기 전에 Ink가 아직 그 획을 쥐고 있는지 찍는다(inkIdle=false면 Ink 안에 남아 있다).
        val sinceFrame = if (lastFrameMs == 0L) -1 else System.nanoTime() / 1_000_000 - lastFrameMs
        trace("감시기 작동 ${inkState()} ${surfaceState()} 마지막프레임=${sinceFrame}ms전 최대프레임간격=${maxFrameGapMs}ms")
        // 시험: 핸드오프를 지금 바로 요청한다. 이후 확정이 오면 「대기만 걸린 것」, 안 오면 pauseInputs 쪽이 막힌 것이다.
        if (applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0) {
            // 라이브러리 내부 전용 API(RestrictedApi)지만 원인 진단용이라 디버그 빌드에서만 일부러 부른다.
            @Suppress("RestrictedApi")
            runCatching { inkView.requestHandoff() }.onFailure { trace("requestHandoff 실패 $it") }
            trace("requestHandoff 요청함")
        }
        commitLifted()
        val dropped = pending.dropLifted()
        if (dropped.isEmpty()) return@Runnable
        Log.w(LOG_TAG, "Ink 확정이 ${INK_CONFIRM_TIMEOUT_MS}ms 안에 오지 않아 예비 저장하고 입력을 풂: ${dropped.size}획")
        dropped.forEach { runCatching { inkView.cancelStroke(it) } }
        // cancelStroke가 펜을 뗀 획에도 듣는지 확인한다: 여전히 inkIdle=false면 Ink 레이어에 획이 남아 잔상이 된다.
        trace("cancelStroke 뒤 ${inkState()} ${surfaceState()}")
        endStrokeIfIdle()
        requestRedraw()
    }

    /** Ink가 확정 획을 넘긴다. 변환해 저장 큐에 넣고, 배경층으로 옮겨 그린다. */
    override fun onStrokesFinished(strokes: Map<InProgressStrokeId, Stroke>) {
        trace("onStrokesFinished ids=${strokes.keys.map(::tag)} known=${strokes.keys.map { pending.contains(it) }} ${surfaceState()}")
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
            subView.text = "글자를 모두 작성했어요"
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
        saveQueue.loadSample(sample.sampleId, transform = { saved ->
            // 저장 당시 칸 크기의 좌표로 다시 그린 뒤 변환으로 현재 칸에 맞춘다. 굵기도 저장된 폭이어야 변환 뒤 칸 대비 굵기가 같다.
            saved.mapNotNull {
                InkStrokes.restore(it, cell, InkStrokes.brush(roleColors.getValue(it.stroke.role), InkBitmaps.brushSize(it.stroke)))
            }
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
                    setSaveNote("저장을 기다리는 중…", problem = true)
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
        val samples = session.samples
        val writtenIds = session.writtenSamples.map { it.sampleId }.toSet()
        strip.show(samples.map { it.character }, samples.indices.filter { samples[it].sampleId in writtenIds }.toSet(), session.sampleIndex, animate = isRestored)
        updateSub()
        scheduleThumbs()
        // 고치는 중에는 이 글자를 다시 쓰면 함께 바뀌는 글자 수를 알려 준다(AI는 다시 돌리지 않는다).
        if (project.isFixing) {
            val count = affectedGlyphs(sample.syllable)?.count
            fixInfo.text = "‘${sample.character}’을 다시 쓰면 함께 바뀌는 글자" + (count?.let { " ${it}자" }.orEmpty()) + " · AI는 다시 돌리지 않고 조합만 해요"
            fixInfo.visibility = View.VISIBLE
        } else {
            fixInfo.visibility = View.GONE
        }
        canvasView.ghost = sample.character.takeIf { RoleGuide.hasGhost(sample) }
        showRoles()
        if (!session.rolesFitBar) {
            Toast.makeText(this, "이전 방식으로 쓴 획이라 막대로 고칠 수 없어요. 고치려면 글자 다시 쓰기를 눌러 주세요.", Toast.LENGTH_LONG).show()
        }
    }

    /** 부제: 지금 글자 위치와 저장 상태. */
    private fun updateSub() {
        val n = session.samples.size
        // 고치는 중에는 어느 글씨체를 고치는지 보여 준다(저장 문제가 있을 때는 그것이 먼저).
        val note = if (saveProblem || !project.isFixing) saveNote else fontName ?: saveNote
        subView.text = "${session.sampleIndex + 1} / ${n}자 · $note"
        subView.setTextColor(if (saveProblem) Color.RED else Theme.SUB)
    }

    private fun setSaveNote(note: String, problem: Boolean) {
        saveNote = note
        saveProblem = problem
        updateSub()
    }

    /** 확정 획과 경계 막대를 세션의 현재 역할로 칠한다. */
    private fun showRoles() {
        val roles = session.currentRoles
        val colors = session.currentStrokeIds.zip(roles) { id, role -> id to roleColors.getValue(role) }.toMap()
        canvasView.recolor(colors::get)
        boundaryBar.show(roles, session.currentSample.layout.hasFinal, session.needsCheck)
        emptyHint.visibility = if (roles.isEmpty()) View.VISIBLE else View.GONE
        scheduleThumbs()
    }

    /** 획 확정·되돌리기·경계 변경이 몰려도 저장소를 한 번만 읽도록 잠깐 모은다. */
    private fun scheduleThumbs() {
        if (thumbsScheduled || !isRestored) return
        thumbsScheduled = true
        strip.postDelayed({
            thumbsScheduled = false
            if (!isDestroyed) refreshThumbs()
        }, THUMB_DELAY_MS)
    }

    /**
     * 보이는 범위(지금 칸 ±6)의 쓴 칸 썸네일을 저장소에서 읽어 원고지 줄에 넣는다. 지금 칸은 늘 다시 읽고
     * 나머지는 없을 때(또는 역할 색이던 것)만 읽는다. 저장을 기다리는 획이 있어 읽지 못하면 빈 칸으로 두고 다시 시도한다.
     */
    private fun refreshThumbs() {
        val samples = session.samples
        val index = session.sampleIndex
        val writtenIds = session.writtenSamples.map { it.sampleId }.toSet()
        val currentId = session.currentSample.sampleId
        for (i in (index - THUMB_RANGE)..(index + THUMB_RANGE)) {
            val id = samples.getOrNull(i)?.sampleId ?: continue
            val current = id == currentId
            if (id !in writtenIds) {
                // 진행 중인 읽기가 있어도 옛 그림이 캐시에 다시 들어가지 않게 무효화한다.
                thumbVersion[id] = (thumbVersion[id] ?: 0) + 1
                thumbLoading.remove(id)
                if (thumbs.remove(id) != null) strip.setThumb(i, null)
                continue
            }
            val stale = thumbs.get(id) == null || id == thumbColored && !current
            if (current || (stale && id !in thumbLoading)) loadThumb(i, id, current)
        }
    }

    private fun loadThumb(index: Int, id: String, current: Boolean) {
        val version = (thumbVersion[id] ?: 0) + 1
        thumbVersion[id] = version
        thumbLoading.add(id)
        val size = THUMB_PX
        saveQueue.loadSample(id, transform = { saved ->
            InkBitmaps.thumbnail(saved, size) { role -> if (current) roleColors.getValue(role) else Theme.INK }
        }) { result ->
            if (isDestroyed) return@loadSample
            if (thumbVersion[id] == version) thumbLoading.remove(id)
            result
                .onSuccess { bitmap ->
                    if (thumbVersion[id] != version) return@onSuccess
                    thumbs.put(id, bitmap)
                    if (current) thumbColored = id else if (thumbColored == id) thumbColored = null
                    strip.setThumb(index, bitmap)
                    thumbFailures = 0
                    // 읽는 동안 지금 칸이 바뀌었으면 색이 어긋난 썸네일이므로 다시 읽는다.
                    if (current != (id == session.currentSample.sampleId)) scheduleThumbs()
                }
                .onFailure {
                    if (++thumbFailures <= THUMB_RETRIES) strip.postDelayed({ if (!isDestroyed) refreshThumbs() }, THUMB_RETRY_MS)
                }
        }
    }

    private fun show(status: SaveQueue.Status) {
        var text = "자동 저장됨"
        if (status.pending > 0) text = "저장 중 (${status.pending})"
        if (status.backlogged) text = "저장이 밀려 잠시 쓸 수 없어요"
        status.lastError?.let { text = "저장 실패: $it" }
        setSaveNote(text, problem = status.lastError != null || status.backlogged)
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
        editButtons.forEach { it.enabledLook(enabled) }
        boundaryBar.isEnabled = enabled
        generateButton.enabledLook(enabled && !isGenerating)
        if (::scaleLabel.isInitialized) updateScale()
    }

    // 생성

    /**
     * 보상을 받은 뒤 생성이 실패하면 다시 만들 때 광고를 또 보게 하지 않는다(성공하면 소진). 화면을 떠나면 사라진다.
     * 보상 전에 광고를 닫아 취소한 경우에는 받은 적이 없으니 켜지지 않는다.
     */
    private var rewardCredit = false

    /** 이 화면에서 진행 중인 AI 생성과 광고의 결과 처리. 화면이 사라질 때 취소하려고 들고 있는다. */
    private var aiGate: GenerationGate<Result<app.songeulkkol.capture.GeneratedFont>>? = null

    /** 확인 대화상자의 단계 카드(시안 1d): 번호 원 + 제목 + 설명. */
    private fun stepCard(number: Int, title: String, sub: String) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = roundRect(Theme.BG, 16f, Theme.LINE)
        setPadding(dp(18), dp(18), dp(18), dp(18))
        addView(
            label("$number", 14f, Color.WHITE, bold = true).apply { gravity = Gravity.CENTER; background = roundRect(Theme.INK, 14f) },
            LinearLayout.LayoutParams(dp(28), dp(28)).apply { bottomMargin = dp(8) },
        )
        addView(label(title, 17f, bold = true).apply { setPadding(0, 0, 0, dp(8)) })
        addView(label(sub, 14f, Theme.SUB).apply { setLineSpacing(0f, 1.2f) })
    }

    /** AI 만들기 확인(시안 1d). 쓴 글자가 없으면 만들 수 없으니 먼저 알린다. */
    private fun confirmGenerateAi() {
        val written = session.writtenSamples.size
        if (written == 0) {
            showTopDialog("아직 쓴 글자가 없어요. 참고 글자를 먼저 써 주세요.")
            return
        }
        showTopDialog(
            "쓰신 ${written}자를 바탕으로 나머지 글자를 만들어요. 1분쯤 걸려요.",
            title = "AI로 나머지 글자 만들기",
            negative = "나중에",
            positive = "광고 보고 만들기",
            extra = LinearLayout(this).apply {
                addView(stepCard(1, "AI가 생성하기", "휴대폰 안에서 글자를 만들어요"), LinearLayout.LayoutParams(0, -1, 1f).apply { marginEnd = dp(6) })
                addView(stepCard(2, "생성하는 동안 광고 보기", "광고가 끝나도 남은 진행 상황을 보여 드려요"), LinearLayout.LayoutParams(0, -1, 1f).apply { marginStart = dp(6) })
            },
        ) { startAiWithAd() }
    }

    /**
     * 광고가 준비됐을 때만 AI 생성을 시작하고 곧바로 광고를 보여 준다. 준비가 안 됐으면 생성은 시작하지 않고 알린다.
     * 앞서 보상을 받았다면(생성 실패 뒤 다시 만들기) 광고 없이 바로 만든다.
     */
    private fun startAiWithAd() {
        val ads = (application as SongeulkkolApp).ads
        if (!rewardCredit && !ads.isReady) {
            val loading = ads.isLoading
            ads.preload()
            showTopDialog(
                if (loading) "광고를 준비하고 있어요. 잠시 뒤에 다시 눌러 주세요."
                else "광고를 불러오지 못해 지금은 AI로 만들 수 없어요. 인터넷 연결을 확인하고 다시 눌러 주세요.",
            )
            return
        }
        generateAi(showAd = !rewardCredit)
    }

    /**
     * AI 생성(TODO 0단계): 쓴 음절을 TTF로 만들어 기기 안 모델([DmFontGenerator])로 글자 이미지를 만들고, 폰트로 바꿔 미리보기로 넘어간다.
     * 입력을 막는 이유: 생성 중 획이 커밋되면 결과가 버려진다(`Superseded`). 생성이 걸리는 동안(GPU 약 30초, GPU를 못 쓰는 기기는 몇 분) 단계와 경과 시간을 전체 화면으로 보여 준다.
     * `showAd`이면 생성과 나란히 보상형 광고를 보여 준다. 결과는 보상을 받은 뒤에만 쓰고([GenerationGate]), 보상 없이 닫으면 생성을 멈춘다.
     */
    private fun generateAi(showAd: Boolean) {
        isGenerating = true
        setInputEnabled(false)
        // 앱이 종료돼도 이어서 만들 수 있게 적어 둔다. 광고를 이미 끝까지 봤으면 이어서 만들 때 광고를 다시 보지 않는다.
        project.setProgress(Progress(Stage.GENERATING, adEarned = !showAd))
        val screen = showGenerating("AI가 글자를 만들고 있어요", AI_STEPS, note = "광고는 끝났어요. 화면을 켜 둔 채 조금만 기다려 주세요.")
        val cookie = System.identityHashCode(this) + 1
        Trace.beginAsyncSection("generateAi", cookie)
        // 취소 정리는 생성이 끝난 뒤(완료 콜백) 한 번만 한다: 도는 중이면 그 콜백이, 이미 끝났으면 게이트가 바로 부른다.
        fun stopGenerating() {
            setInputEnabled(true)
            hideGenerating()
            project.setProgress(Progress(Stage.WRITING, adEarned = rewardCredit))
        }
        val gate = GenerationGate<Result<app.songeulkkol.capture.GeneratedFont>>(
            deliver = { result -> onAiResult(result, screen) },
            cancel = { if (!isGenerating && !isDestroyed) stopGenerating() },
        )
        aiGate = gate
        // 진행은 생성 스레드에서 오므로 메인으로 넘긴다. 단계가 이미 바뀐 뒤 늦게 온 값은 그 단계 막대를 흔들지 않게 무시한다.
        // 취소는 다음 진행 보고 때 예외로 알려 모델이 자원을 닫고 멈추게 한다.
        fun progress(stage: Int): (Int, Int) -> Unit = { done, total ->
            gate.throwIfCancelled()
            runOnUiThread { if (overlay === screen && screen.stage == stage) screen.setProgress(done, total) }
        }
        // 원고지에는 처음 만든 글자만 채운다(칸 수만큼). 세는 것은 생성 스레드 하나만 한다.
        var shownGlyphs = 0
        val onGlyph = { gray: ByteArray ->
            if (shownGlyphs < GeneratingOverlay.CELLS) {
                shownGlyphs++
                runOnUiThread { if (overlay === screen) screen.addGlyph(gray) }
            }
        }
        val dm = DmFontGenerator(applicationContext, onProgress = progress(1), onGlyph = onGlyph)
        val seg = SegModel(applicationContext, log = { Log.i(LOG_TAG, it) }, onProgress = progress(2))
        // 모델 호출 직전이 실제 단계 경계다(생성 스레드에서 오므로 화면 갱신은 메인으로 넘긴다).
        saveQueue.generateComposedSeg(
            fontFamily,
            { input ->
                gate.throwIfCancelled()
                runOnUiThread { screen.setStage(1) }
                dm.generate(input)
            },
            { response, codepoints ->
                gate.throwIfCancelled()
                runOnUiThread { screen.setStage(2) }
                seg.run(response, codepoints)
            },
        ) { result ->
            Trace.endAsyncSection("generateAi", cookie)
            isGenerating = false
            // 화면이 먼저 닫혀도 단계가 「생성 중」으로 남지 않게 한다(결과는 쓰지 못하니 다시 만들어야 한다. 보상은 이미 받았으면 유지).
            if (isDestroyed) {
                project.setProgress(Progress(Stage.WRITING, adEarned = rewardCredit))
                return@generateComposedSeg
            }
            if (gate.isCancelled) stopGenerating() else gate.onResult(result)
        }
        if (!showAd) {
            gate.onEarned()
            return
        }
        (application as SongeulkkolApp).ads.show(
            this,
            onEarned = {
                rewardCredit = true
                project.setProgress(Progress(Stage.GENERATING, adEarned = true))
                gate.onEarned()
            },
            onClosed = { failed ->
                gate.onAdClosed()
                if (gate.isCancelled && !isDestroyed) {
                    if (failed) showTopDialog("광고를 보여 주지 못해 만들지 못했어요. 잠시 뒤에 다시 눌러 주세요.")
                    else Toast.makeText(this, "광고를 끝까지 봐야 AI로 만들 수 있어요.", Toast.LENGTH_SHORT).show()
                }
            },
        )
    }

    /** 보상을 받은 뒤 도착한(또는 붙들어 둔) 생성 결과를 쓴다. */
    private fun onAiResult(result: Result<app.songeulkkol.capture.GeneratedFont>, screen: GeneratingOverlay) {
        setInputEnabled(true)
        result
            .onSuccess { font ->
                rewardCredit = false
                screen.setStage(3)
                font.ai?.let { Log.i(LOG_TAG, "AI 폰트 ${it.mapped.length}자, ${"%.1f".format(it.seconds)}초") }
                if (font.askSlots.isNotEmpty()) Log.i(LOG_TAG, "조각을 떼지 못한 슬롯 ${font.askSlots.size}개: ${font.askSlots}")
                (application as SongeulkkolApp).preview = rememberBuilt(font, firstBuild = true)
                // 조각을 새로 맞춘 검수 글자를 보여 준다. 글자를 못 구하면 바로 미리보기로 간다.
                saveQueue.reviewChars { chars ->
                    if (isDestroyed) return@reviewChars
                    val app = application as SongeulkkolApp
                    val review = chars.getOrNull()?.takeIf { it.isNotEmpty() }
                    app.reviewChars = review
                    project.setProgress(Progress(if (review != null) Stage.REVIEW else Stage.DONE))
                    startActivity(
                        Intent(this, if (review != null) ReviewActivity::class.java else PreviewActivity::class.java)
                            .putExtra(PreviewActivity.EXTRA_FAMILY, fontFamily)
                            .putExtra(SongeulkkolApp.EXTRA_PROJECT, key),
                    )
                    hideGenerating()
                }
            }
            .onFailure {
                hideGenerating()
                // 보상은 이미 받았으니 다시 만들 때는 광고 없이 바로 만든다(`rewardCredit`).
                project.setProgress(Progress(Stage.WRITING, adEarned = rewardCredit))
                showGenerationError(it)
            }
    }

    /** 만든 폰트를 홈 카드에서 그 글씨체로 보여 주려고 보관한다. */
    private fun rememberBuilt(font: app.songeulkkol.capture.GeneratedFont, firstBuild: Boolean = false) =
        (application as SongeulkkolApp).library.saveBuilt(key, font, firstBuild)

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
        // 검수에서 시작했으면 진행 상태에 그때 고른 조각이 남아 있다(touched). 끝나면 검수로 돌아간다.
        val fromReview = project.progress.touched
        // 조합은 다시 해도 같은 결과라, 이 동안 앱이 종료되면 이어서 다시 한다.
        project.setProgress(project.progress.copy(stage = Stage.FINISHING))
        isGenerating = true
        setInputEnabled(false)
        showGenerating("글자를 다시 맞추고 있어요", listOf("조각 다시 맞추기"), showGlyphs = false)
        val cookie = System.identityHashCode(this) + 2
        Trace.beginAsyncSection("rebuildComposed", cookie)
        saveQueue.rebuildComposed(fontFamily) { result ->
            Trace.endAsyncSection("rebuildComposed", cookie)
            isGenerating = false
            hideGenerating()
            if (isDestroyed) return@rebuildComposed
            setInputEnabled(true)
            result
                .onSuccess { font ->
                    // 처음 생성에 걸린 시간은 저장해 둔 값을 보여 준다(다시 맞춘 시간이 아니라).
                    (application as SongeulkkolApp).preview = rememberBuilt(font)
                    // 바뀐 글자 중 대표만 미리보기에서 따로 보여 준다(고친 글자 + 슬롯을 함께 쓰는 글자).
                    val affected = fixed.flatMap { affectedGlyphs(it.syllable)?.samples.orEmpty() }.distinct().take(MAX_CHANGED_SHOWN)
                    val changed = fixed.joinToString("") { it.character } + affected.joinToString("") { String(Character.toChars(it.toInt())) }
                    project.endFix()
                    fun toPreview() {
                        project.setProgress(Progress(Stage.DONE))
                        startActivity(
                            Intent(this, PreviewActivity::class.java)
                                .putExtra(PreviewActivity.EXTRA_FAMILY, fontFamily)
                                .putExtra(SongeulkkolApp.EXTRA_PROJECT, key)
                                .putExtra(PreviewActivity.EXTRA_CHANGED, changed),
                        )
                    }
                    if (!fromReview) return@onSuccess toPreview()
                    // 검수에서 시작한 다시 쓰기는 검수 화면으로 돌아가 다시 맞춘 글자를 최종 검수한다. 고른 조각은 다시 썼으니 비운다.
                    saveQueue.reviewChars { chars ->
                        if (isDestroyed) return@reviewChars
                        val review = chars.getOrNull()?.takeIf { it.isNotEmpty() } ?: return@reviewChars toPreview()
                        (application as SongeulkkolApp).reviewChars = review
                        project.setProgress(Progress(Stage.REVIEW, touched = true))
                        startActivity(
                            Intent(this, ReviewActivity::class.java)
                                .putExtra(PreviewActivity.EXTRA_FAMILY, fontFamily)
                                .putExtra(SongeulkkolApp.EXTRA_PROJECT, key),
                        )
                    }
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
        showTopDialog(message, negative = "취소", positive = "다시 만들기") { rebuildAfterFix() }
    }

    /** 생성 중 전체 화면을 올린다. 끝나면 [hideGenerating]. 그동안 뒤로 가기는 막는다. */
    private fun showGenerating(heading: String, steps: List<String>, showGlyphs: Boolean = true, note: String = GeneratingOverlay.DEFAULT_NOTE): GeneratingOverlay {
        hideGenerating()
        val screen = GeneratingOverlay(this, titleText(), heading, steps, showGlyphs, note).apply { padForSystemBars() }
        overlay = screen
        blockBack.isEnabled = true
        root.addView(screen, FrameLayout.LayoutParams(-1, -1))
        return screen
    }

    private fun hideGenerating() {
        overlay?.let(root::removeView)
        overlay = null
        blockBack.isEnabled = false
    }

    private fun showGenerationError(error: Throwable) {
        val (message, retry) = when (error) {
            is BridgeException.NothingToGenerate -> "아직 쓴 글자가 없어요. 참고 글자를 먼저 써 주세요." to false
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
        if (retry) {
            showTopDialog(message, negative = "취소", positive = "다시 만들기") { startAiWithAd() }
        } else {
            showTopDialog(message)
        }
    }

    private fun confirm(message: String, onConfirm: () -> Unit) {
        showTopDialog(message, negative = "취소", positive = "넘어가기", onPositive = onConfirm)
    }
}
