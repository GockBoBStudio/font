package app.songeulkkol

import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Toast
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.core.content.FileProvider
import app.songeulkkol.capture.SampleSpec
import app.songeulkkol.capture.Stage
import app.songeulkkol.ui.SwipeCard
import app.songeulkkol.ui.Theme
import app.songeulkkol.ui.dodum
import app.songeulkkol.ui.dp
import app.songeulkkol.ui.isTablet
import app.songeulkkol.ui.label
import app.songeulkkol.ui.outlineButton
import app.songeulkkol.ui.roundRect
import app.songeulkkol.ui.showTopDialog
import app.songeulkkol.ui.textButton
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 홈: 내 글씨체 목록. 카드마다 그 글씨체로 이름과 예시 문장을 보여 준다(만든 폰트가 있을 때).
 * 새 글씨체는 점선 카드로 시작하고, 카드를 왼쪽으로 밀면 삭제한다. 내비게이션은 호스트가 소유한다.
 */
class MainActivity : ComponentActivity() {
    private val app get() = application as SongeulkkolApp

    private lateinit var header: TextView
    private lateinit var list: LinearLayout
    private var opening = false
    private val homeDir get() = File(cacheDir, "home")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val tablet = isTablet
        val pad = dp(if (tablet) 40 else 16)
        header = label("", 16f, Theme.SUB)
        list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, dp(if (tablet) 40 else 24), pad, dp(32))
            // 고지 화면은 제목 줄 오른쪽 글자 버튼으로 연다(누르는 요소는 화면 위쪽에만 둔다).
            addView(
                LinearLayout(context).apply {
                    gravity = Gravity.CENTER_VERTICAL
                    addView(label("손글꼴", if (tablet) 34f else 28f, serif = true, bold = true), LinearLayout.LayoutParams(0, -2, 1f))
                    addView(textButton("오픈소스 라이선스", Theme.SUB) { startActivity(Intent(context, LicensesActivity::class.java)) })
                },
            )
            addView(header, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6); bottomMargin = dp(if (tablet) 24 else 16) })
            addView(list, LinearLayout.LayoutParams(-1, -2))
        }
        setContentView(
            ScrollView(this).apply {
                setBackgroundColor(Theme.BG)
                padForSystemBars()
                addView(content)
            },
        )
    }

    override fun onResume() {
        super.onResume()
        render()
    }

    private fun render() {
        val fonts = app.library.list()
        header.text = "내 글씨체 ${fonts.size}개"
        list.removeAllViews()
        homeDir.deleteRecursively()
        for (f in fonts) list.addView(card(f), LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(16) })
        list.addView(newCard(), LinearLayout.LayoutParams(-1, dp(if (isTablet) 150 else 104)))
    }

    /** 만든 폰트 파일이 있으면 그 글씨체. 없으면 UI 글꼴. */
    private fun typefaceOf(f: FontEntry): Typeface? = runCatching {
        val src = app.library.ttfFile(f.id).takeIf { it.exists() } ?: return null
        homeDir.mkdirs()
        // Typeface는 파일에서만 만들 수 있다. 만든 시각을 이름에 넣어 다시 만든 폰트와 구분한다.
        val copy = File(homeDir, "${f.id}-${f.builtAt}.ttf").also { if (!it.exists()) src.copyTo(it) }
        Typeface.Builder(copy).build()
    }.getOrNull()

    private fun card(f: FontEntry): View {
        val tablet = isTablet
        val face = typefaceOf(f)
        val total = SampleSpec.aiReferences.size
        fun own(text: String, sp: Float, color: Int, bold: Boolean = false) = label(text, sp, color, bold, serif = true).apply {
            // 만든 글씨체가 있으면 그것으로, 없으면 바탕체.
            if (face != null) typeface = face
            maxLines = 1
        }
        val name = own(f.name, if (tablet) 48f else 38f, Theme.INK, bold = true)
        val sample = own("다람쥐 헌 쳇바퀴에 타고파", if (tablet) 26f else 21f, Color.parseColor("#5A5047"))
        val status = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            val resume = resumeLabel(f)
            if (resume != null) {
                // 앱이 종료되기 전에 하던 일이 있으면 그것부터 보인다. 카드를 누르면 마지막 화면으로 간다.
                addView(label(resume, 14f, Theme.ACCENT, bold = true))
            } else if (f.isDone) {
                val built = SimpleDateFormat("M월 d일", Locale.KOREA).format(Date(f.builtAt))
                // 글자 수는 태블릿 카드에만 둔다(시안 1a·2a).
                addView(label(if (tablet) "완성 · ${"%,d".format(f.glyphs)}자 · $built" else "완성 · $built", 14f, Theme.SUB))
            } else {
                addView(label("작성 중 · ${f.written} / ${total}자", 14f, Theme.SUB))
                val bar = View(context).apply { background = roundRect(Theme.TRACK, 3f) }
                val fill = View(context).apply { background = roundRect(Theme.ACCENT, 3f) }
                addView(
                    android.widget.FrameLayout(context).apply {
                        addView(bar, android.widget.FrameLayout.LayoutParams(-1, -1))
                        addView(fill, android.widget.FrameLayout.LayoutParams(0, -1).also { lp -> post { lp.width = (width * f.written.coerceAtMost(total) / total.toFloat()).toInt(); fill.layoutParams = lp } })
                    },
                    LinearLayout.LayoutParams(dp(if (tablet) 160 else 100), dp(6)).apply { marginStart = dp(12) },
                )
            }
        }
        val texts = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(name)
            addView(sample)
            addView(status, LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(8) })
        }
        val row = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            background = roundRect(Theme.SURFACE, 20f, Theme.LINE)
            setPadding(dp(if (tablet) 28 else 20), dp(if (tablet) 24 else 18), dp(if (tablet) 28 else 20), dp(if (tablet) 24 else 18))
            addView(texts, LinearLayout.LayoutParams(0, -2, 1f))
            // 폰은 폭이 좁아 버튼 없이 카드를 누르면 열린다(시안 2a). 내보내기는 완성 화면에서 한다.
            if (tablet) {
                val resuming = resumeLabel(f) != null
                val action = outlineButton(if (resuming) "이어서 하기" else if (f.isDone) "내보내기" else "이어 쓰기") { if (!resuming && f.isDone) share(f) else openLast(f) }
                addView(action, LinearLayout.LayoutParams(-2, dp(48)).apply { marginStart = dp(12) })
            }
            setOnClickListener { openLast(f) }
        }
        return SwipeCard(this, row) { confirmDelete(f) }
    }

    private fun newCard(): View = LinearLayout(this).apply {
        gravity = Gravity.CENTER
        background = android.graphics.drawable.GradientDrawable().apply {
            cornerRadius = dp(20).toFloat()
            setStroke(dp(2), Color.parseColor("#CDC2AE"), dp(8).toFloat(), dp(6).toFloat())
            setColor(Color.TRANSPARENT)
        }
        addView(label("+", 30f, Theme.FAINT).apply { typeface = dodum(); setPadding(0, 0, dp(14), 0) })
        addView(label("새 글씨체 만들기", if (isTablet) 30f else 24f, Theme.FAINT, bold = true, serif = true))
        setOnClickListener { startActivity(Intent(this@MainActivity, NewFontActivity::class.java)) }
    }

    /** 앱이 종료되기 전에 하던 일이 있으면 카드에 보일 한 줄. 없으면 `null`. */
    private fun resumeLabel(f: FontEntry): String? = when (Stage.of(f.stage)) {
        Stage.GENERATING -> "AI로 만드는 중 · 이어서 만들기"
        Stage.REVIEW -> "검수 중 · 이어서 하기"
        Stage.FIXING, Stage.FINISHING -> "다시 쓰기 ${f.fixCount}자 · 이어서 하기"
        else -> null
    }

    /** 마지막으로 하던 화면으로 간다: 검수는 검수 화면, 생성·다시 쓰기는 작성 화면(거기서 이어 한다), 그 밖에는 완성·작성 화면. */
    private fun openLast(f: FontEntry) {
        when (Stage.of(f.stage)) {
            Stage.REVIEW -> {
                // 다른 글씨체의 결과가 남아 있지 않게 비워 두면 검수 화면이 저장소에서 스스로 불러온다.
                app.preview = null
                app.reviewChars = null
                startActivity(
                    Intent(this, ReviewActivity::class.java)
                        .putExtra(PreviewActivity.EXTRA_FAMILY, f.name)
                        .putExtra(SongeulkkolApp.EXTRA_PROJECT, f.id),
                )
            }
            Stage.GENERATING, Stage.FIXING, Stage.FINISHING -> openWriting(f)
            else -> if (f.isDone) openDone(f) else openWriting(f)
        }
    }

    private fun openWriting(f: FontEntry) {
        startActivity(Intent(this, CaptureActivity::class.java).putExtra(SongeulkkolApp.EXTRA_PROJECT, f.id))
    }

    /** 만든 글씨체를 연다: 저장된 획에서 조합만 다시 해(AI 모델은 돌리지 않는다) 완성 화면으로 간다. */
    private fun openDone(f: FontEntry) {
        // 다시 맞추는 동안 같은 카드를 또 누르면 두 번 만들지 않게 한다.
        if (opening) return
        // 만들 때 저장해 둔 폰트와 요약이 있으면 다시 조합하지 않고 바로 연다(조합은 수 초 걸린다).
        app.library.preview(f.id)?.let { saved ->
            showPreview(f, saved)
            return
        }
        opening = true
        Toast.makeText(this, "여는 중…", Toast.LENGTH_SHORT).show()
        val project = app.project(f.id)
        project.restoreIfNeeded {
            project.saveQueue.rebuildComposed(f.name) { result ->
                opening = false
                if (isDestroyed) return@rebuildComposed
                result
                    .onSuccess { font ->
                        // 요약이 생기기 전에 만든 글씨체: 이번에 저장해 다음부터는 바로 연다.
                        showPreview(f, app.library.saveBuilt(f.id, font, firstBuild = false))
                    }
                    .onFailure { showTopDialog("글씨체를 열지 못했어요. 이어 쓰기로 열어 다시 만들어 주세요.", negative = "닫기", positive = "이어 쓰기") { openWriting(f) } }
            }
        }
    }

    private fun showPreview(f: FontEntry, info: PreviewInfo) {
        app.preview = info
        // 빈 문자열이면 「검수를 마친 AI 흐름」으로 본다.
        app.reviewChars = ""
        startActivity(
            Intent(this, PreviewActivity::class.java)
                .putExtra(PreviewActivity.EXTRA_FAMILY, f.name)
                .putExtra(SongeulkkolApp.EXTRA_PROJECT, f.id),
        )
    }

    private fun share(f: FontEntry) {
        val src = app.library.ttfFile(f.id)
        val uri = runCatching {
            val dir = File(File(cacheDir, "export"), System.currentTimeMillis().toString()).apply { mkdirs() }
            FileProvider.getUriForFile(this, "$packageName.files", File(dir, "${FontLibrary.fileName(f.name)}.ttf").also { src.copyTo(it, overwrite = true) })
        }.getOrElse {
            showTopDialog("파일을 준비하지 못했어요.")
            return
        }
        val send = Intent(Intent.ACTION_SEND).setType("font/ttf").putExtra(Intent.EXTRA_STREAM, uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        startActivity(Intent.createChooser(send, "폰트 내보내기"))
    }

    private fun confirmDelete(f: FontEntry) {
        showTopDialog(
            "‘${f.name}’의 쓴 글씨와 만든 폰트가 모두 지워져요. 되돌릴 수 없어요.",
            title = "글씨체 삭제",
            negative = "취소",
            positive = "삭제",
        ) {
            app.deleteFont(f.id)
            render()
        }.setOnCancelListener { render() }
    }
}
