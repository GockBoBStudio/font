package app.songeulkkol

import android.content.Intent
import android.content.pm.ApplicationInfo
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Toast
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.core.content.FileProvider
import app.songeulkkol.capture.SampleSpec
import app.songeulkkol.ui.SwipeCard
import app.songeulkkol.ui.Theme
import app.songeulkkol.ui.batang
import app.songeulkkol.ui.dodum
import app.songeulkkol.ui.dp
import app.songeulkkol.ui.isTablet
import app.songeulkkol.ui.label
import app.songeulkkol.ui.outlineButton
import app.songeulkkol.ui.roundRect
import app.songeulkkol.ui.showTopDialog
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
import uniffi.mobile_bridge.buildSmokeFont
import uniffi.mobile_bridge.coreVersion

/**
 * 홈: 내 글씨체 목록. 카드마다 그 글씨체로 이름과 예시 문장을 보여 준다(만든 폰트가 있을 때).
 * 새 글씨체는 점선 카드로 시작하고, 카드를 왼쪽으로 밀면 삭제한다. 내비게이션은 호스트가 소유한다.
 */
class MainActivity : ComponentActivity() {
    // 코어 호출은 메인 스레드에서 하지 않는다. 생성 작업용 큐(debug 스모크).
    private val generation = Executors.newSingleThreadExecutor()
    private val debuggable get() = applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
    private val app get() = application as SongeulkkolApp

    private lateinit var header: TextView
    private lateinit var list: LinearLayout
    private lateinit var debugStatus: TextView
    private lateinit var debugPreview: TextView
    private var opening = false
    private val homeDir get() = File(cacheDir, "home")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val tablet = isTablet
        val pad = dp(if (tablet) 40 else 16)
        header = label("", 16f, Theme.SUB)
        list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        debugStatus = label("", 14f, Theme.SUB)
        debugPreview = TextView(this).apply {
            text = "가"
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 96f)
            gravity = Gravity.CENTER
        }
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, dp(if (tablet) 40 else 24), pad, dp(32))
            addView(label("손글꼴", if (tablet) 34f else 28f, serif = true, bold = true))
            addView(header, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6); bottomMargin = dp(if (tablet) 24 else 16) })
            addView(list, LinearLayout.LayoutParams(-1, -2))
            if (debuggable) addView(debugControls(), LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(32) })
        }
        setContentView(
            ScrollView(this).apply {
                setBackgroundColor(Theme.BG)
                padForSystemBars()
                addView(content)
            },
        )
        if (debuggable) debugStatus.text = coreVersion()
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
            if (f.isDone) {
                addView(label("완성 · ${"%,d".format(f.glyphs)}자 · ${SimpleDateFormat("M월 d일", Locale.KOREA).format(Date(f.builtAt))}", 14f, Theme.SUB))
            } else {
                addView(label("작성 중 · ${f.written} / ${total}자", 14f, Theme.SUB))
                val bar = View(context).apply { background = roundRect(Color.parseColor("#E6DDCC"), 3f) }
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
                val action = outlineButton(if (f.isDone) "내보내기" else "이어 쓰기") { if (f.isDone) share(f) else openWriting(f) }
                addView(action, LinearLayout.LayoutParams(-2, dp(48)).apply { marginStart = dp(12) })
            }
            setOnClickListener { if (f.isDone) openDone(f) else openWriting(f) }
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

    private fun openWriting(f: FontEntry) {
        startActivity(Intent(this, CaptureActivity::class.java).putExtra(SongeulkkolApp.EXTRA_PROJECT, f.id))
    }

    /** 만든 글씨체를 연다: 저장된 획에서 조합만 다시 해(AI 모델은 돌리지 않는다) 완성 화면으로 간다. */
    private fun openDone(f: FontEntry) {
        // 다시 맞추는 동안 같은 카드를 또 누르면 두 번 만들지 않게 한다.
        if (opening) return
        opening = true
        Toast.makeText(this, "여는 중…", Toast.LENGTH_SHORT).show()
        val project = app.project(f.id)
        project.restoreIfNeeded {
            project.saveQueue.rebuildComposed(f.name) { result ->
                opening = false
                if (isDestroyed) return@rebuildComposed
                result
                    .onSuccess { font ->
                        app.preview = font
                        // 빈 문자열이면 「검수를 마친 AI 흐름」으로 본다(미리보기가 보조 동작을 숨긴다).
                        app.reviewChars = ""
                        startActivity(
                            Intent(this, PreviewActivity::class.java)
                                .putExtra(PreviewActivity.EXTRA_FAMILY, f.name)
                                .putExtra(SongeulkkolApp.EXTRA_PROJECT, f.id),
                        )
                    }
                    .onFailure { showTopDialog("글씨체를 열지 못했어요. 이어 쓰기로 열어 다시 만들어 주세요.", negative = "닫기", positive = "이어 쓰기") { openWriting(f) } }
            }
        }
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

    /** debug 전용: Rust TTF 스모크, 규칙 기반 236자 비교, 안내 문구. */
    private fun debugControls(): View {
        fun button(text: String, action: () -> Unit) = outlineButton(text) { action() }
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(label("debug", 13f, Theme.FAINT))
            addView(debugStatus)
            addView(button("스모크: Rust TTF로 ‘가’ 렌더링") { runSmoke() })
            addView(button("규칙 기반 236자 열기") {
                startActivity(Intent(this@MainActivity, CaptureActivity::class.java).putExtra(SongeulkkolApp.EXTRA_PROJECT, SongeulkkolApp.RULE))
            })
            addView(debugPreview)
        }
    }

    private fun runSmoke() {
        generation.execute {
            val result = runCatching {
                val file = File(cacheDir, "smoke.ttf")
                file.writeBytes(buildSmokeFont())
                Typeface.createFromFile(file)
            }
            runOnUiThread {
                result
                    .onSuccess {
                        debugPreview.typeface = it
                        debugStatus.text = "${coreVersion()}\n스모크 성공: 사각형이 보이면 FFI→TTF 경로 정상"
                    }
                    .onFailure { debugStatus.text = "스모크 실패: ${it.javaClass.simpleName}" }
            }
        }
    }

    override fun onDestroy() {
        generation.shutdown()
        super.onDestroy()
    }
}
