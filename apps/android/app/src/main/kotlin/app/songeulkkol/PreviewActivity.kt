package app.songeulkkol

import android.app.AlertDialog
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.view.Gravity
import android.view.View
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
import java.io.File
import uniffi.mobile_bridge.affectedGlyphs

/** 생성한 폰트 미리보기와 내보내기(iOS `PreviewViewController`와 같은 구성). 폰트는 앱 안에서만 쓰고 시스템에 설치하지 않는다. */
class PreviewActivity : ComponentActivity() {
    companion object {
        const val EXTRA_FAMILY = "family"
        /** 글자를 고친 뒤 열 때: 고친 글자와 함께 바뀐 대표 글자(미리보기에서 따로 보여 준다). */
        const val EXTRA_CHANGED = "changed"
        /** AI 생성 결과의 첫 예문. 2,350자 전체는 너무 길어 예문으로 보여 준다. */
        const val AI_SAMPLE = "다람쥐 헌 쳇바퀴에 타고파\n안녕하세요 반갑습니다\n오늘 날씨가 참 맑고 좋네요\n키스의 고유조건은 입술끼리 만나야 하고"
        private const val EXPORT_RETENTION_MS = 24 * 60 * 60 * 1000L
    }

    /**
     * 기본 AI 흐름(36자 → AI 생성 → 검수 → 폰트)에서는 고치기가 검수 화면의 「수정하기」 한 번이고, 다시 쓴 뒤에는 확인 없이 폰트로 온다.
     * 그래서 이 흐름의 미리보기에는 「더 쓸 글자」·「이 글자 고치기」·「마지막 고치기 되돌리기」를 두지 않는다(규칙 기반 236자 프로젝트는 둔다).
     */
    private val reviewed
        get() = intent.getStringExtra(SongeulkkolApp.EXTRA_PROJECT) == SongeulkkolApp.Kind.AI.name &&
            (application as SongeulkkolApp).reviewChars != null

    private lateinit var font: GeneratedFont
    private lateinit var family: String

    /** 공유용 임시 복사본. 저장소 파일은 다음 생성 때 지워지므로 직접 공유하지 않는다. */
    private val exportDir get() = File(cacheDir, "export")
    private val previewDir get() = File(cacheDir, "preview")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // 프로세스가 다시 시작돼 결과가 없으면 닫는다. 작성 화면에서 다시 만들면 된다.
        font = (application as SongeulkkolApp).preview ?: return finish()
        family = intent.getStringExtra(EXTRA_FAMILY) ?: "font"
        title = "미리보기"

        val report = font.report
        val ai = font.ai
        val summary = footnote(
            when {
                ai != null && report != null ->
                    "r${font.revision} · 조합 ${ai.mapped.codePointCount(0, ai.mapped.length)}자 · AI 조각 ${report.aiSlots.size}자리 · ${"%.1f".format(ai.seconds)}초"
                ai != null -> "r${font.revision} · AI 생성 ${ai.mapped.codePointCount(0, ai.mapped.length)}자 · ${"%.1f".format(ai.seconds)}초"
                report != null -> "r${font.revision} · 조합 ${report.mapped.codePointCount(0, report.mapped.length)}자 · 비어 있는 자모 자리 ${report.missingSlotCount}개"
                else -> "r${font.revision}"
            },
        )
        val sample = EditText(this).apply {
            // 조합 폰트(`ai`와 `report`가 모두 있음)는 실제로 만든 글자만 보여 준다. 이미지만으로 만든 AI 폰트는 고정 예문.
            setText(if (report != null) report.mapped else if (ai != null) AI_SAMPLE else "")
            textSize = if (report == null && ai != null) 40f else 64f
            // 여러 줄을 입력해도 화면 밖으로 커지지 않게 높이를 고정하고 안에서 스크롤한다.
            height = (260 * resources.displayMetrics.density).toInt()
            gravity = Gravity.TOP
            background = GradientDrawable().apply {
                setStroke(resources.displayMetrics.density.toInt().coerceAtLeast(1), Color.LTGRAY)
                cornerRadius = 8 * resources.displayMetrics.density
            }
        }
        val changed = TextView(this).apply {
            textSize = 32f
            intent.getStringExtra(EXTRA_CHANGED)?.takeIf { it.isNotEmpty() }?.let { text = "다시 만든 글자\n$it" }
        }
        val typeface = loadTypeface()
        if (typeface != null) {
            sample.typeface = typeface
            changed.typeface = typeface
        } else {
            summary.text = "폰트를 읽지 못했어요."
            summary.setTextColor(Color.RED)
        }
        val hint = footnote("직접 입력해 볼 수 있어요. 만들지 못한 글자는 시스템 글꼴로 보입니다.")
        val supplement = TextView(this).apply {
            textSize = 16f
            if (!reviewed && report != null && report.supplement.isNotEmpty()) {
                text = "더 쓸 글자 ${report.supplement.size}자\n" +
                    (if (font.askSlots.isNotEmpty()) "AI 조각을 믿지 못해 비워 둔 자리 ${font.askSlots.size}개가 들어 있어요.\n" else "") +
                    report.supplement.joinToString("\n") { "${it.syllable} (${it.groupLabel}) — ${it.slots.joinToString(", ")}" }
            }
        }
        val missing = TextView(this).apply {
            textSize = 16f
            if (report != null && report.writtenUnmapped.isNotEmpty()) {
                text = "만들지 못한 글자\n" + report.writtenUnmapped.joinToString("\n") { "${it.syllable} — ${it.slots.joinToString(", ")} 없음" }
            }
        }
        val fix = fixControls()
        val write = writeControls()
        val undo = undoControls()
        val export = Button(this).apply {
            text = "내보내기"
            setOnClickListener { export() }
        }

        val space = (16 * resources.displayMetrics.density).toInt()
        val stack = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            for (v in listOfNotNull(export, summary, changed.takeIf { it.text.isNotEmpty() }, fix, undo, sample, hint, write, supplement, missing)) {
                addView(v, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = space })
            }
        }
        // 목록이 길거나 키보드가 올라와도 모든 내용에 닿을 수 있게 스크롤 안에 둔다(키보드 높이는 padForSystemBars가 반영).
        setContentView(ScrollView(this).apply {
            padForSystemBars(extra = space)
            addView(stack)
        })
    }

    /**
     * 「이 글자 고치기」 입력. 조합 폰트에서만 보인다(`report`와 프로젝트가 있을 때). 입력한 글자가 영향을 주는 글자 수를 보여 주고,
     * 확인하면 작성 화면이 그 글자를 새 표본으로 쓰게 한다. 만들 수 없는 글자(음절이 아님)는 안내만 한다.
     */
    private fun fixControls(): LinearLayout? {
        if (reviewed) return null
        val kind = intent.getStringExtra(SongeulkkolApp.EXTRA_PROJECT)?.let(SongeulkkolApp.Kind::valueOf) ?: return null
        if (font.report == null) return null
        val input = EditText(this).apply {
            hint = "고칠 글자 한 자"
            filters = arrayOf(android.text.InputFilter.LengthFilter(2))
            maxLines = 1
        }
        val start = Button(this).apply {
            text = "이 글자 고치기"
            setOnClickListener { askFix(kind, input.text.toString().trim()) }
        }
        return LinearLayout(this).apply {
            addView(input, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            addView(start)
        }
    }

    /**
     * 「마지막 고치기 되돌리기」: 마지막 고치기(「이 글자 고치기」·「써 주세요」 한 번)에서 쓴 획을 끄고 조합만 다시 한다. 고친 적이 없으면 숨겨 둔다.
     * 되돌린 글자는 직전 고치기, 처음 쓴 것, AI 조각 순으로 돌아간다. 고친 글자 기록은 저장소에 남아 있어 앱을 다시 열어도 보인다.
     */
    private fun undoControls(): Button? {
        if (reviewed) return null
        val kind = intent.getStringExtra(SongeulkkolApp.EXTRA_PROJECT)?.let(SongeulkkolApp.Kind::valueOf) ?: return null
        if (font.report == null) return null
        val queue = (application as SongeulkkolApp).project(kind).saveQueue
        return Button(this).apply {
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
        AlertDialog.Builder(this)
            .setMessage("‘${chars.toList().joinToString(" ")}’을 고치기 전으로 되돌려요. 쓴 글씨는 지워지지 않고 이전 것이 다시 쓰여요. AI 모델은 다시 돌리지 않아요.")
            .setNegativeButton("취소", null)
            .setPositiveButton("되돌리기") { _, _ ->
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
            .show()
    }

    /** 되돌린 결과로 이 화면을 다시 만든다(`onCreate`가 `preview`를 다시 읽고 버튼도 다시 판단한다). */
    private fun showUndone(result: GeneratedFont, characters: String) {
        (application as SongeulkkolApp).preview = result
        intent.putExtra(EXTRA_CHANGED, characters)
        recreate()
    }

    private fun showUndoError() {
        AlertDialog.Builder(this).setMessage("되돌리지 못했어요. 이 화면을 닫고 작성 화면에서 다시 시도해 주세요.").setPositiveButton("확인", null).show()
    }

    /**
     * 「써 주세요」: 더 쓸 글자 목록(`report.supplement`)을 차례로 쓰러 간다. AI 조각을 믿지 못해 비운 슬롯도 이 목록에 들어 있다.
     * 조합 폰트에서만 보이고 목록이 비면 없다. 건너뛴 글자는 다시 만든 뒤 목록에 그대로 남는다.
     */
    private fun writeControls(): Button? {
        if (reviewed) return null
        val kind = intent.getStringExtra(SongeulkkolApp.EXTRA_PROJECT)?.let(SongeulkkolApp.Kind::valueOf) ?: return null
        val chars = font.report?.supplement?.mapNotNull { it.syllable.singleOrNull() }.orEmpty()
        if (chars.isEmpty()) return null
        return Button(this).apply {
            text = "더 쓸 글자 ${chars.size}자 쓰러 가기"
            setOnClickListener {
                AlertDialog.Builder(this@PreviewActivity)
                    .setMessage(
                        "${chars.joinToString(" ")}\n\n${chars.size}자를 차례로 써요. 건너뛰어도 되고, 쓰고 나면 AI 모델은 다시 돌리지 않고 조합만 다시 해요.",
                    )
                    .setNegativeButton("취소", null)
                    .setPositiveButton("쓰러 가기") { _, _ ->
                        val app = application as SongeulkkolApp
                        if (app.project(kind).beginFix(chars, "써 주세요")) finish()
                    }
                    .show()
            }
        }
    }

    private fun askFix(kind: SongeulkkolApp.Kind, text: String) {
        val cp = text.codePoints().toArray().singleOrNull()
        val info = cp?.let { affectedGlyphs(it.toUInt()) }
        if (cp == null || info == null || cp > 0xFFFF) {
            AlertDialog.Builder(this).setMessage("고칠 글자는 한글 한 자만 넣을 수 있어요.").setPositiveButton("확인", null).show()
            return
        }
        val examples = info.samples.joinToString(" ") { String(Character.toChars(it.toInt())) }
        AlertDialog.Builder(this)
            .setMessage(
                "‘$text’을 다시 쓰면 함께 바뀌는 글자 ${info.count}개" +
                    (if (examples.isEmpty()) "" else "\n예: $examples") +
                    "\n\n쓰고 나면 AI 모델은 다시 돌리지 않고 조합만 다시 해요.",
            )
            .setNegativeButton("취소", null)
            .setPositiveButton("쓰러 가기") { _, _ ->
                val app = application as SongeulkkolApp
                if (app.project(kind).beginFix(text[0])) finish()
            }
            .show()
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
            AlertDialog.Builder(this).setMessage("파일을 준비하지 못했어요.").setPositiveButton("확인", null).show()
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
        return File(dir, "${family.replace(' ', '-')}-r${font.revision}.ttf").apply { writeBytes(font.data) }
    }

    private fun footnote(text: String) = TextView(this).apply {
        this.text = text
        textSize = 13f
        setTextColor(Color.GRAY)
    }
}
