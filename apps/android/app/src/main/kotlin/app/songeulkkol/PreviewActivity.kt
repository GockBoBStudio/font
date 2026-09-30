package app.songeulkkol

import android.app.AlertDialog
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.view.Gravity
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.core.content.FileProvider
import app.songeulkkol.capture.GeneratedFont
import java.io.File

/** 생성한 폰트 미리보기와 내보내기(iOS `PreviewViewController`와 같은 구성). 폰트는 앱 안에서만 쓰고 시스템에 설치하지 않는다. */
class PreviewActivity : ComponentActivity() {
    companion object {
        const val EXTRA_FAMILY = "family"
        /** AI 생성 결과의 첫 예문. 2,350자 전체는 너무 길어 예문으로 보여 준다. */
        const val AI_SAMPLE = "다람쥐 헌 쳇바퀴에 타고파\n안녕하세요 반갑습니다\n오늘 날씨가 참 맑고 좋네요\n키스의 고유조건은 입술끼리 만나야 하고"
        private const val EXPORT_RETENTION_MS = 24 * 60 * 60 * 1000L
    }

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
        val typeface = loadTypeface()
        if (typeface != null) {
            sample.typeface = typeface
        } else {
            summary.text = "폰트를 읽지 못했어요."
            summary.setTextColor(Color.RED)
        }
        val hint = footnote("직접 입력해 볼 수 있어요. 만들지 못한 글자는 시스템 글꼴로 보입니다.")
        val supplement = TextView(this).apply {
            textSize = 16f
            if (report != null && report.supplement.isNotEmpty()) {
                text = "더 쓸 글자 ${report.supplement.size}자\n" +
                    report.supplement.joinToString("\n") { "${it.syllable} (${it.groupLabel}) — ${it.slots.joinToString(", ")}" }
            }
        }
        val missing = TextView(this).apply {
            textSize = 16f
            if (report != null && report.writtenUnmapped.isNotEmpty()) {
                text = "만들지 못한 글자\n" + report.writtenUnmapped.joinToString("\n") { "${it.syllable} — ${it.slots.joinToString(", ")} 없음" }
            }
        }
        val export = Button(this).apply {
            text = "내보내기"
            setOnClickListener { export() }
        }

        val space = (16 * resources.displayMetrics.density).toInt()
        val stack = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            for (v in listOf(export, summary, sample, hint, supplement, missing)) {
                addView(v, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = space })
            }
        }
        // 목록이 길거나 키보드가 올라와도 모든 내용에 닿을 수 있게 스크롤 안에 둔다(키보드 높이는 padForSystemBars가 반영).
        setContentView(ScrollView(this).apply {
            padForSystemBars(extra = space)
            addView(stack)
        })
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
