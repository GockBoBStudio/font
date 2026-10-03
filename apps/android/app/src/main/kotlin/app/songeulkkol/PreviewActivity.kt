package app.songeulkkol

import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.text.Editable
import android.text.InputFilter
import android.text.InputType
import android.text.TextWatcher
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.core.content.FileProvider
import app.songeulkkol.capture.GeneratedFont
import app.songeulkkol.capture.SaveQueue
import app.songeulkkol.capture.SaveQueueException
import app.songeulkkol.ui.Ruled
import app.songeulkkol.ui.Theme
import app.songeulkkol.ui.Toolbar
import app.songeulkkol.ui.dodum
import app.songeulkkol.ui.dp
import app.songeulkkol.ui.isTablet
import app.songeulkkol.ui.label
import app.songeulkkol.ui.enabledLook
import app.songeulkkol.ui.outlineButton
import app.songeulkkol.ui.primaryButton
import app.songeulkkol.ui.roundRect
import app.songeulkkol.ui.showRenameDialog
import app.songeulkkol.ui.showPopover
import app.songeulkkol.ui.showTopDialog
import app.songeulkkol.ui.showTopMenu
import app.songeulkkol.ui.titleBlock
import java.io.File
import uniffi.mobile_bridge.affectedGlyphs

/**
 * 완성 화면: 만든 폰트로 예시 문장을 보고, 직접 써 보고, 글자를 다시 쓰고, 내보낸다(iOS `PreviewViewController`와 같은 구성).
 * 이미 저장돼 있으니 저장 버튼은 없다. 동작은 모두 위쪽 도구줄에 있다. 폰트는 앱 안에서만 쓰고 시스템에 설치하지 않는다.
 */
class PreviewActivity : ComponentActivity() {
    companion object {
        const val EXTRA_FAMILY = "family"
        /** 글자를 고친 뒤 열 때: 고친 글자와 함께 바뀐 대표 글자(미리보기에서 따로 보여 준다). */
        const val EXTRA_CHANGED = "changed"
        /** AI 생성 결과의 예문. 만든 글자 전체는 너무 길어 예문으로 보여 준다. */
        const val AI_SAMPLE = "다람쥐 헌 쳇바퀴에 타고파\n안녕하세요 반갑습니다\n오늘 날씨가 참 맑고 좋네요\n키스의 고유조건은 입술끼리 만나야 하고"
        private const val EXPORT_RETENTION_MS = 24 * 60 * 60 * 1000L
        /** 예시 글자 크기(작게·보통·크게, sp). */
        private val SIZES = floatArrayOf(32f, 46f, 62f)
        private const val STATE_SIZE = "size"
    }

    private val key by lazy { intent.getStringExtra(SongeulkkolApp.EXTRA_PROJECT) ?: FontLibrary.LEGACY_ID }

    /**
     * 기본 AI 흐름(AI 생성 → 검수 → 폰트)에서는 고치기가 「글자 다시 쓰기」·검수의 「다시 쓰기」 한 번이고, 다시 쓴 뒤에는 확인 없이 폰트로 온다.
     * 그래서 이 흐름에는 「더 쓸 글자」·「마지막 고치기 되돌리기」를 두지 않는다(규칙 기반 236자 프로젝트는 둔다).
     */
    private val reviewed
        get() = key != SongeulkkolApp.RULE && (application as SongeulkkolApp).reviewChars != null

    private lateinit var font: GeneratedFont
    private lateinit var family: String
    private var sizeIndex = 1
    /** 만든 폰트로 만든 글꼴. 읽지 못했으면 null. 팝오버가 큰 칸·예시에 쓴다. */
    private var userFace: Typeface? = null

    /** 공유용 임시 복사본. 저장소 파일은 다음 생성 때 지워지므로 직접 공유하지 않는다. */
    private val exportDir get() = File(cacheDir, "export")
    private val previewDir get() = File(cacheDir, "preview")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // 프로세스가 다시 시작돼 결과가 없으면 닫는다. 작성 화면에서 다시 만들면 된다.
        font = (application as SongeulkkolApp).preview ?: return finish()
        family = intent.getStringExtra(EXTRA_FAMILY) ?: "font"
        sizeIndex = savedInstanceState?.getInt(STATE_SIZE) ?: 1

        val tablet = isTablet
        val pad = dp(if (tablet) 40 else 16)
        val report = font.report
        val ai = font.ai
        val glyphs = (report?.mapped ?: ai?.mapped)?.let { it.codePointCount(0, it.length) }
        val name = (application as SongeulkkolApp).library[key]?.name ?: "미리보기"

        userFace = loadTypeface()
        val sampleText = if (report != null && !reviewed && ai == null) report.mapped else if (report != null || ai != null) AI_SAMPLE else ""
        val sample = TextView(this).apply {
            text = sampleText
            setTextColor(Theme.INK)
            background = roundRect(Theme.SURFACE, 16f, Theme.LINE)
            setPadding(dp(if (tablet) 32 else 18), dp(12), dp(if (tablet) 32 else 18), dp(12))
        }
        val changed = TextView(this).apply {
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 32f)
            setTextColor(Theme.INK)
            intent.getStringExtra(EXTRA_CHANGED)?.takeIf { it.isNotEmpty() }?.let { text = "다시 만든 글자\n$it" }
        }
        val tryIt = EditText(this).apply {
            setText(if (reviewed || ai != null) "" else "")
            hint = "여기에 써 보세요"
            setHintTextColor(Theme.FAINT)
            setTextColor(Theme.INK)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            gravity = Gravity.TOP
            minHeight = dp(if (tablet) 260 else 160)
            background = roundRect(Theme.SURFACE, 16f, Theme.INK, 2f)
            setPadding(dp(if (tablet) 32 else 18), dp(12), dp(if (tablet) 32 else 18), dp(12))
        }
        val footerSummary = label(
            when {
                ai != null && report != null -> "조합 ${glyphs}자 · AI 조각 ${report.aiSlots.size}자리 · ${"%.1f".format(ai.seconds)}초"
                ai != null -> "AI 생성 ${glyphs}자 · ${"%.1f".format(ai.seconds)}초"
                report != null -> "조합 ${glyphs}자 · 비어 있는 자모 자리 ${report.missingSlotCount}개"
                else -> ""
            },
            13f,
            Theme.SUB,
        )
        fun applySize() {
            val sp = SIZES[sizeIndex] * (if (tablet) 1f else 0.7f)
            for (v in listOf(sample, tryIt)) {
                v.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp)
                userFace?.let { v.typeface = it }
            }
            val line = (sp * resources.displayMetrics.scaledDensity * 1.5f).toInt()
            for (v in listOf(sample, tryIt)) v.setLineSpacing((line - v.paint.getFontMetrics().let { it.descent - it.ascent }).coerceAtLeast(0f), 1f)
            sample.foreground = Ruled(line, dp(12))
        }
        if (userFace == null) footerSummary.text = "폰트를 읽지 못했어요."

        fun sizeToggle(): LinearLayout {
            val box = LinearLayout(this).apply {
                background = roundRect(Color.TRANSPARENT, 10f, Theme.OUTLINE)
                clipToOutline = true
            }
            val labels = listOf("작게", "보통", "크게")
            fun paint() = labels.forEachIndexed { i, _ ->
                (box.getChildAt(i) as TextView).apply {
                    setTextColor(if (i == sizeIndex) Color.WHITE else Theme.INK)
                    setBackgroundColor(if (i == sizeIndex) Theme.INK else Color.TRANSPARENT)
                }
            }
            labels.forEachIndexed { i, text ->
                box.addView(
                    label(text, 15f).apply {
                        setPadding(dp(16), dp(10), dp(16), dp(10))
                        setOnClickListener { sizeIndex = i; applySize(); paint() }
                    },
                )
            }
            paint()
            return box
        }
        applySize()

        val back = outlineButton("‹ 홈") { goHome() }
        val (titleBox, _, sub) = titleBlock(name, "✓ 저장됨" + (glyphs?.let { " · ${it}자" } ?: ""), Theme.OK)
        titleBox.setOnClickListener { renameFont() }
        val rewrite = outlineButton(if (tablet) "글자 다시 쓰기" else "다시 쓰기") {}.takeIf { report != null }
        val export = outlineButton("내보내기") {}
        rewrite?.setOnClickListener { showFixPopover(it) }
        export.setOnClickListener { showExportMenu(it) }
        val toolbar = Toolbar(this)
        if (tablet) {
            toolbar.row(72, listOf(back, titleBox), listOfNotNull(rewrite, export), divider = true)
        } else {
            toolbar.row(60, listOf(back, titleBox), emptyList())
            // 폰: 두 버튼이 한 줄을 반씩 나눠 쓴다(시안 2d).
            toolbar.row(64, listOfNotNull(rewrite, export), emptyList(), divider = true, equalWidth = true)
        }

        val space = dp(14)
        val stack = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, dp(32), pad, dp(32))
            fun add(v: View?, top: Int = 0) {
                v ?: return
                addView(v, LinearLayout.LayoutParams(-1, -2).apply { topMargin = top })
            }
            add(
                LinearLayout(context).apply {
                    gravity = Gravity.CENTER_VERTICAL
                    addView(label("예시 문장", 20f, serif = true, bold = true), LinearLayout.LayoutParams(0, -2, 1f))
                    addView(sizeToggle())
                },
            )
            add(changed.takeIf { it.text.isNotEmpty() }, space)
            add(sample, space)
            add(label("직접 써 보기", 20f, serif = true, bold = true), dp(28))
            add(tryIt, space)
            add(label("만들지 못한 글자는 시스템 글꼴로 보여요.", 14f, Theme.SUB), dp(10))
            add(footerSummary, dp(10))
            // 규칙 기반 236자(비교용)에서만 보이는 보조 동작.
            add(undoControls(), dp(20))
            add(writeControls(), dp(10))
            add(
                TextView(context).apply {
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f)
                    setTextColor(Theme.INK)
                    typeface = dodum()
                    if (!reviewed && report != null && report.supplement.isNotEmpty()) {
                        text = "더 쓸 글자 ${report.supplement.size}자\n" +
                            (if (font.askSlots.isNotEmpty()) "AI 조각을 믿지 못해 비워 둔 자리 ${font.askSlots.size}개가 들어 있어요.\n" else "") +
                            report.supplement.joinToString("\n") { "${it.syllable} (${it.groupLabel}) — ${it.slots.joinToString(", ")}" }
                    }
                }.takeIf { it.text.isNotEmpty() },
                dp(20),
            )
            add(
                TextView(context).apply {
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f)
                    setTextColor(Theme.INK)
                    typeface = dodum()
                    if (report != null && report.writtenUnmapped.isNotEmpty()) {
                        text = "만들지 못한 글자\n" + report.writtenUnmapped.joinToString("\n") { "${it.syllable} — ${it.slots.joinToString(", ")} 없음" }
                    }
                }.takeIf { it.text.isNotEmpty() },
                dp(20),
            )
        }
        // 목록이 길거나 키보드가 올라와도 모든 내용에 닿을 수 있게 스크롤 안에 둔다(키보드 높이는 padForSystemBars가 반영).
        setContentView(
            LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundColor(Theme.BG)
                padForSystemBars()
                addView(toolbar, LinearLayout.LayoutParams(-1, -2))
                addView(ScrollView(this@PreviewActivity).apply { addView(stack) }, LinearLayout.LayoutParams(-1, 0, 1f))
            },
        )
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putInt(STATE_SIZE, sizeIndex)
    }

    /** 고치기 세션을 시작했으니 작성 화면으로 간다. 홈에서 바로 열었으면 아래에 작성 화면이 없으므로 새로 연다(있으면 그 화면으로 돌아간다). */
    private fun openCapture() {
        startActivity(
            Intent(this, CaptureActivity::class.java)
                .putExtra(SongeulkkolApp.EXTRA_PROJECT, key)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
        )
        finish()
    }

    /** 제목을 눌러 이름을 바꾼다. 폰트 안의 이름도 맞추려고 조합을 다시 하고, 끝나면 새 결과로 이 화면을 다시 만든다. */
    private fun renameFont() {
        val app = application as SongeulkkolApp
        val current = app.library[key]?.name ?: return
        showRenameDialog(current, FontLibrary.MAX_NAME) { name ->
            app.renameFont(key, name) { rebuilt ->
                if (isDestroyed) return@renameFont
                rebuilt?.let { app.preview = it }
                intent.putExtra(EXTRA_FAMILY, name)
                recreate()
                // 다시 만들기가 실패하면 파일 이름은 새 이름이지만 폰트 안의 이름은 옛 이름이다. 알려 준다.
                if (rebuilt == null) showTopDialog("이름은 바꿨지만 폰트 안의 이름은 다음에 만들 때 맞춰져요.")
            }
        }
    }

    private fun goHome() {
        startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
        finish()
    }

    private fun showExportMenu(anchor: View) {
        showTopMenu(
            listOf(
                Triple("TTF 파일로 저장", "$family.ttf · 다운로드 폴더") { saveToDownloads() },
                Triple("다른 앱으로 보내기", "메신저, 드라이브, 메일") { export() },
            ),
            anchor,
        )
    }

    /**
     * 「글자 다시 쓰기」(시안 1j): 버튼 아래 팝오버. 한 글자를 넣으면 큰 칸에 만든 글씨체로 보여 주고 함께 바뀌는 글자 수와 예시를 알려 준다.
     * 한글 한 자일 때만 「쓰러 가기」가 켜지고, 누르면 작성 화면이 그 글자를 새 표본으로 쓰게 한다.
     */
    private fun showFixPopover(anchor: View) {
        val face = userFace
        val cellSize = dp(if (isTablet) 96 else 72)
        // 입력은 보이지 않는 EditText가 받고 칸은 보여 주기만 한다(`NewFontActivity`와 같다).
        val input = EditText(this).apply {
            filters = arrayOf(InputFilter.LengthFilter(2))
            maxLines = 1
            inputType = InputType.TYPE_CLASS_TEXT
            imeOptions = EditorInfo.IME_ACTION_DONE
            alpha = 0f
        }
        val cell = TextView(this).apply {
            gravity = Gravity.CENTER
            setTextSize(TypedValue.COMPLEX_UNIT_SP, if (isTablet) 64f else 48f)
            setTextColor(Theme.INK)
            face?.let { typeface = it }
            background = roundRect(Color.WHITE, 12f, Theme.ACCENT, 2f)
        }
        val count = label("", 15f, Theme.SUB)
        val examples = TextView(this).apply {
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 30f)
            setTextColor(Theme.INK)
            letterSpacing = 0.15f
            face?.let { typeface = it }
        }
        val go = primaryButton("쓰러 가기", 48) {}
        fun cp(): Int? = input.text.toString().trim().codePoints().toArray().singleOrNull()
        fun refresh() {
            val text = input.text.toString().trim()
            val result = cp()?.takeIf { it <= 0xFFFF }?.let { affectedGlyphs(it.toUInt()) }
            cell.text = text
            examples.text = result?.samples?.joinToString(" ") { String(Character.toChars(it.toInt())) }.orEmpty()
            count.text = when {
                text.isEmpty() -> "함께 바뀌는 글자를 보려면 한 자를 넣어 주세요"
                result == null -> "한글 한 자만 넣을 수 있어요"
                else -> "함께 바뀌는 글자 ${result.count}자"
            }
            go.enabledLook(result != null)
        }
        input.addTextChangedListener(object : TextWatcher {
            override fun afterTextChanged(s: Editable?) = refresh()
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
        })
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(label("다시 쓸 글자 한 자", 20f, serif = true, bold = true))
            addView(
                LinearLayout(context).apply {
                    gravity = Gravity.CENTER_VERTICAL
                    addView(cell, LinearLayout.LayoutParams(cellSize, cellSize))
                    addView(
                        LinearLayout(context).apply {
                            orientation = LinearLayout.VERTICAL
                            addView(count)
                            addView(examples, LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(6) })
                        },
                        LinearLayout.LayoutParams(0, -2, 1f).apply { marginStart = dp(16) },
                    )
                },
                LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(16) },
            )
            addView(label("쓰고 나면 AI는 다시 돌리지 않고 조합만 다시 해요.", 14f, Theme.SUB), LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(14) })
            addView(input, LinearLayout.LayoutParams(1, 1))
        }
        lateinit var dialog: android.app.Dialog
        fun begin() {
            val c = cp() ?: return
            if (c > 0xFFFF || affectedGlyphs(c.toUInt()) == null) return
            dialog.dismiss()
            if ((application as SongeulkkolApp).project(key).beginFix(c.toChar())) openCapture()
        }
        go.setOnClickListener { begin() }
        input.setOnEditorActionListener { _, _, _ -> begin(); true }
        val buttons = LinearLayout(this).apply {
            gravity = Gravity.END
            addView(outlineButton("취소", 48) { dialog.dismiss() }, LinearLayout.LayoutParams(-2, dp(48)).apply { marginEnd = dp(10) })
            addView(go, LinearLayout.LayoutParams(-2, dp(48)))
        }
        box.addView(buttons, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(18) })
        dialog = showPopover(box, anchor, 440)
        dialog.window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_VISIBLE or WindowManager.LayoutParams.SOFT_INPUT_ADJUST_NOTHING)
        // 키보드를 내린 뒤에도 칸을 누르면 다시 올라온다(이미 포커스가 있어도 `showSoftInput`은 따로 불러야 한다).
        cell.setOnClickListener {
            input.requestFocus()
            getSystemService(android.view.inputmethod.InputMethodManager::class.java).showSoftInput(input, 0)
        }
        refresh()
        input.requestFocus()
    }

    /**
     * 「마지막 고치기 되돌리기」: 마지막 고치기(「이 글자 고치기」·「써 주세요」 한 번)에서 쓴 획을 끄고 조합만 다시 한다. 고친 적이 없으면 숨겨 둔다.
     * 되돌린 글자는 직전 고치기, 처음 쓴 것, AI 조각 순으로 돌아간다. 고친 글자 기록은 저장소에 남아 있어 앱을 다시 열어도 보인다.
     */
    private fun undoControls(): Button? {
        if (reviewed) return null
        if (font.report == null) return null
        val queue = (application as SongeulkkolApp).project(key).saveQueue
        return outlineButton("") {}.apply {
            visibility = View.GONE
            queue.lastFixCharacters { result ->
                val chars = result.getOrNull()?.takeIf { it.isNotEmpty() } ?: return@lastFixCharacters
                if (isDestroyed) return@lastFixCharacters
                text = "마지막 고치기 되돌리기 (${chars.toList().joinToString(" ")})"
                visibility = View.VISIBLE
                setOnClickListener { confirmUndo(queue, chars) }
            }
        }
    }

    private fun confirmUndo(queue: SaveQueue, chars: String) {
        showTopDialog(
            "‘${chars.toList().joinToString(" ")}’을 고치기 전으로 되돌려요. 쓴 글씨는 지워지지 않고 이전 것이 다시 쓰여요. AI 모델은 다시 돌리지 않아요.",
            negative = "취소",
            positive = "되돌리기",
        ) {
                queue.undoLastFix(family) { result ->
                    if (isDestroyed) return@undoLastFix
                    result
                        .onSuccess { showUndone(it.font, it.characters) }
                        .onFailure { e ->
                            if (e is SaveQueueException) return@onFailure showUndoError()
                            // 획은 이미 꺼졌는데 조합만 실패했다. 화면을 옛 결과로 두면 버튼이 어긋나므로 조합을 한 번 더 한다.
                            queue.rebuildComposed(family) { retry ->
                                if (isDestroyed) return@rebuildComposed
                                retry.onSuccess { showUndone(it, chars) }.onFailure { showUndoError() }
                            }
                        }
            }
        }
    }

    /** 되돌린 결과로 이 화면을 다시 만든다(`onCreate`가 `preview`를 다시 읽고 버튼도 다시 판단한다). */
    private fun showUndone(result: GeneratedFont, characters: String) {
        (application as SongeulkkolApp).preview = result
        intent.putExtra(EXTRA_CHANGED, characters)
        recreate()
    }

    private fun showUndoError() {
        showTopDialog("되돌리지 못했어요. 이 화면을 닫고 작성 화면에서 다시 시도해 주세요.")
    }

    /**
     * 「써 주세요」: 더 쓸 글자 목록(`report.supplement`)을 차례로 쓰러 간다. AI 조각을 믿지 못해 비운 슬롯도 이 목록에 들어 있다.
     * 조합 폰트에서만 보이고 목록이 비면 없다. 건너뛴 글자는 다시 만든 뒤 목록에 그대로 남는다.
     */
    private fun writeControls(): Button? {
        if (reviewed) return null
        val chars = font.report?.supplement?.mapNotNull { it.syllable.singleOrNull() }.orEmpty()
        if (chars.isEmpty()) return null
        return outlineButton("") {}.apply {
            text = "더 쓸 글자 ${chars.size}자 쓰러 가기"
            setOnClickListener {
                showTopDialog(
                    "${chars.joinToString(" ")}\n\n${chars.size}자를 차례로 써요. 건너뛰어도 되고, 쓰고 나면 AI 모델은 다시 돌리지 않고 조합만 다시 해요.",
                    negative = "취소",
                    positive = "쓰러 가기",
                ) {
                    val app = application as SongeulkkolApp
                    if (app.project(key).beginFix(chars, "써 주세요")) openCapture()
                }
            }
        }
    }

    /** 이미 열린 미리보기에 새 결과가 오면(나눠 만들기의 다음 단계) 화면을 다시 만들어 `SongeulkkolApp.preview`를 다시 읽는다. */
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        recreate()
    }

    /** `Typeface`는 파일에서만 만들 수 있으므로 미리보기용 복사본을 쓴다. 실패하면 `null`. */
    private fun loadTypeface(): Typeface? = runCatching {
        previewDir.deleteRecursively()
        previewDir.mkdirs()
        val file = File(previewDir, "preview-r${font.revision}.ttf").apply { writeBytes(font.data) }
        Typeface.Builder(file).build()
    }.getOrNull()

    override fun onDestroy() {
        // 미리보기 복사본만 지운다. 공유한 파일은 받는 앱이 나중에 읽을 수 있어 남겨 둔다(writeExportCopy에서 오래된 것만 정리).
        if (isFinishing) {
            previewDir.deleteRecursively()
            // 폰트 바이트를 프로세스가 끝날 때까지 들고 있지 않는다.
            (application as SongeulkkolApp).preview = null
        }
        super.onDestroy()
    }

    private fun export() {
        val uri = runCatching {
            FileProvider.getUriForFile(this, "$packageName.files", writeExportCopy())
        }.getOrElse {
            showTopDialog("파일을 준비하지 못했어요.")
            return
        }
        val send = Intent(Intent.ACTION_SEND)
            .setType("font/ttf")
            .putExtra(Intent.EXTRA_STREAM, uri)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        startActivity(Intent.createChooser(send, "폰트 내보내기"))
    }

    /**
     * 파일 이름에 리비전을 넣어 다시 만든 폰트와 구분한다. `ACTION_SEND`는 받는 앱이 다 읽었는지 알려 주지 않으므로
     * 내보낼 때마다 새 폴더에 쓰고 지우지 않는다. 하루 지난 복사본만 정리한다.
     */
    private fun writeExportCopy(): File {
        val now = System.currentTimeMillis()
        exportDir.listFiles()?.filter { now - it.lastModified() > EXPORT_RETENTION_MS }?.forEach { it.deleteRecursively() }
        val dir = File(exportDir, now.toString()).apply { mkdirs() }
        return File(dir, "${FontLibrary.fileName(family)}.ttf").apply { writeBytes(font.data) }
    }

    /** 다운로드 폴더에 TTF를 저장한다(MediaStore, 권한 불필요). */
    private fun saveToDownloads() {
        val name = "${FontLibrary.fileName(family)}.ttf"
        val values = android.content.ContentValues().apply {
            put(android.provider.MediaStore.Downloads.DISPLAY_NAME, name)
            put(android.provider.MediaStore.Downloads.MIME_TYPE, "font/ttf")
            put(android.provider.MediaStore.Downloads.RELATIVE_PATH, android.os.Environment.DIRECTORY_DOWNLOADS)
        }
        val saved = runCatching {
            val uri = contentResolver.insert(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)!!
            contentResolver.openOutputStream(uri)!!.use { it.write(font.data) }
        }
        showTopDialog(if (saved.isSuccess) "다운로드 폴더에 $name 을 저장했어요." else "저장하지 못했어요.")
    }

    private fun footnote(text: String) = label(text, 13f, Theme.SUB)
}
