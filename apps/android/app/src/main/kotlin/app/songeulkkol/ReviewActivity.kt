package app.songeulkkol

import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.FrameLayout
import android.widget.GridLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import app.songeulkkol.capture.GeneratedFont
import app.songeulkkol.ui.Theme
import app.songeulkkol.ui.Toolbar
import app.songeulkkol.ui.dp
import app.songeulkkol.ui.enabledLook
import app.songeulkkol.ui.isTablet
import app.songeulkkol.ui.label
import app.songeulkkol.ui.outlineButton
import app.songeulkkol.ui.primaryButton
import app.songeulkkol.ui.roundRect
import app.songeulkkol.ui.squareButton
import app.songeulkkol.ui.textButton
import app.songeulkkol.ui.titleBlock
import java.io.File

/** 가로 폭에 맞춰 정사각형이 되는 칸. */
private class SquareFrame(context: Context) : FrameLayout(context) {
    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) = super.onMeasure(widthMeasureSpec, widthMeasureSpec)
}

/**
 * AI가 만든 조각을 새로 맞춘 글자를 한눈에 보고 잘못된 것을 누르는 검수 화면(AI 만들기의 마지막 확인).
 *
 * 글자는 AI가 만든 음절 그대로가 아니라 초·중·종성 조각을 다른 글자의 것과 맞춘 것이라, 조각 분리가 틀리면 어색하게 보인다.
 * 위쪽 도구줄에 「N자 다시 쓰기」(표시한 글자의 초·중·종성 조각을 만든 글자를 다시 쓰게 한다, `SaveQueue.rewriteChars`)와
 * 「다음 단계」(지금 폰트로 미리보기·내보내기)가 있다. 다 쓰고 나면 다시 검수하지 않고 곧바로 폰트를 만든다(`CaptureActivity.finishFix`).
 * 만들지 못한 글자는 처음부터 표시하고 「못 만듦」이라고 적는다.
 */
class ReviewActivity : ComponentActivity() {
    private lateinit var font: GeneratedFont
    private lateinit var chars: List<String>
    private val touched = linkedSetOf<String>()
    private lateinit var rewriteButton: Button
    private lateinit var nextButton: Button
    private lateinit var subView: TextView
    private val cells = mutableMapOf<String, Pair<FrameLayout, TextView>>()
    private val badges = mutableMapOf<String, TextView>()
    private val missing = mutableSetOf<String>()
    private val key by lazy { intent.getStringExtra(SongeulkkolApp.EXTRA_PROJECT) ?: FontLibrary.LEGACY_ID }
    private val reviewDir get() = File(cacheDir, "review")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = application as SongeulkkolApp
        // 프로세스가 다시 시작돼 결과가 없으면 닫는다. 작성 화면에서 다시 만들면 된다.
        font = app.preview ?: return finish()
        val text = app.reviewChars ?: return finish()
        chars = text.codePoints().toArray().map { String(Character.toChars(it)) }
        // 조각을 못 떼 만들지 못한 글자는 시스템 글꼴로 멀쩡히 보이므로 처음부터 표시해 둔다. 수정하기가 그 조각의 출처 글자를 다시 쓰게 한다.
        val mapped = font.report?.mapped
        if (mapped != null) missing.addAll(chars.filter { it !in mapped })
        val saved = savedInstanceState?.getStringArrayList(STATE_TOUCHED)
        if (saved != null) touched.addAll(saved) else touched.addAll(missing)

        val typeface = runCatching {
            reviewDir.deleteRecursively()
            reviewDir.mkdirs()
            Typeface.Builder(File(reviewDir, "review-r${font.revision}.ttf").apply { writeBytes(font.data) }).build()
        }.getOrNull()
        // 만든 폰트를 못 읽으면 시스템 글꼴이 멀쩡한 글자처럼 보여 검수가 무의미해진다. 승인하지 못하게 닫는다.
        if (typeface == null) {
            Toast.makeText(this, "만든 폰트를 읽지 못했어요. 작성 화면에서 다시 만들어 주세요.", Toast.LENGTH_LONG).show()
            return finish()
        }

        val tablet = isTablet
        val columns = if (tablet) 6 else 5
        val gap = dp(if (tablet) 10 else 8)
        val pad = dp(if (tablet) 24 else 12)

        val back = squareButton("‹") { finish() }
        val (titleBox, _, sub) = titleBlock("글자 검수", "")
        subView = sub!!
        rewriteButton = primaryButton("", if (tablet) 48 else 48, if (tablet) 16f else 15f) { rewrite() }
        nextButton = outlineButton("다음 단계 ›", 48, if (tablet) 16f else 15f) { makeFont() }
        val clear = textButton("모두 해제") { clearAll() }
        val toolbar = Toolbar(this)
        if (tablet) {
            toolbar.row(72, listOf(back, titleBox), listOf(rewriteButton, nextButton), divider = true)
        } else {
            toolbar.row(60, listOf(back, titleBox), listOf(clear))
            toolbar.row(64, emptyList(), listOf(rewriteButton, nextButton), divider = true)
        }

        val guide = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Theme.SURFACE)
            setPadding(pad, dp(12), pad, dp(12))
            addView(label("모양이 이상한 글자를 눌러 표시하세요. 만들지 못한 글자는 미리 표시해 두었어요.", 15f, Theme.SUB), LinearLayout.LayoutParams(0, -2, 1f))
            if (tablet) addView(clear)
        }

        val grid = GridLayout(this).apply { columnCount = columns }
        for (c in chars) {
            val glyph = TextView(this).apply {
                this.text = c
                setTextSize(android.util.TypedValue.COMPLEX_UNIT_SP, if (tablet) 46f else 30f)
                setTextColor(Theme.INK)
                this.typeface = typeface
                gravity = Gravity.CENTER
                includeFontPadding = false
            }
            val badge = TextView(this).apply {
                setTextSize(android.util.TypedValue.COMPLEX_UNIT_SP, if (tablet) 12f else 10f)
                setTextColor(Theme.ACCENT)
                gravity = Gravity.CENTER
            }
            val cell = SquareFrame(this).apply {
                addView(glyph, FrameLayout.LayoutParams(-1, -1))
                addView(badge, FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.END).apply { setMargins(0, dp(4), dp(6), 0) })
                setOnClickListener { toggle(c) }
            }
            cells[c] = cell to glyph
            badges[c] = badge
            grid.addView(
                cell,
                GridLayout.LayoutParams(GridLayout.spec(GridLayout.UNDEFINED, 1f), GridLayout.spec(GridLayout.UNDEFINED, 1f)).apply {
                    width = 0
                    setMargins(gap / 2, gap / 2, gap / 2, gap / 2)
                },
            )
        }
        setContentView(
            LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundColor(Theme.BG)
                padForSystemBars()
                addView(toolbar, LinearLayout.LayoutParams(-1, -2))
                if (tablet) addView(guide, LinearLayout.LayoutParams(-1, -2))
                addView(
                    ScrollView(this@ReviewActivity).apply { setPadding(pad - gap / 2, dp(12), pad - gap / 2, dp(12)); clipToPadding = false; addView(grid) },
                    LinearLayout.LayoutParams(-1, 0, 1f),
                )
            },
        )
        cells.keys.forEach(::paint)
        refresh()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putStringArrayList(STATE_TOUCHED, ArrayList(touched))
    }

    private fun toggle(c: String) {
        if (!touched.remove(c)) touched.add(c)
        paint(c)
        refresh()
    }

    private fun clearAll() {
        val old = touched.toList()
        touched.clear()
        old.forEach(::paint)
        refresh()
    }

    private fun paint(c: String) {
        val on = c in touched
        val (cell, _) = cells[c] ?: return
        cell.background = if (on) roundRect(Theme.SELECTED_BG, 10f, Theme.ACCENT, 3f) else roundRect(Theme.SURFACE, 10f, Theme.LINE)
        badges[c]?.apply {
            visibility = if (on) View.VISIBLE else View.GONE
            if (c in missing) {
                text = "못 만듦"
                background = null
            } else {
                text = "✓"
                setTextColor(Color.WHITE)
                background = roundRect(Theme.ACCENT, 11f)
                minWidth = dp(22)
                minHeight = dp(22)
            }
        }
    }

    private fun refresh() {
        val n = touched.size
        subView.text = if (isTablet) "${chars.size}자" else "${chars.size}자 중 ${n}자 표시"
        rewriteButton.text = if (isTablet) (if (n == 0) "다시 쓰기" else "표시한 ${n}자 다시 쓰기") else "${n}자 다시 쓰기"
        // 표시한 글자가 없으면 다시 쓸 것이 없다. 그대로 쓰려면 「다음 단계」.
        rewriteButton.enabledLook(n > 0)
    }

    /** 지금 폰트가 최종본이다. 미리보기·내보내기로 간다. 만들지 못한 글자는 시스템 글꼴로 보인다. */
    private fun makeFont() {
        startActivity(
            Intent(this, PreviewActivity::class.java)
                .putExtra(PreviewActivity.EXTRA_FAMILY, intent.getStringExtra(PreviewActivity.EXTRA_FAMILY) ?: "font")
                .putExtra(SongeulkkolApp.EXTRA_PROJECT, key),
        )
        finish()
    }

    /** 표시한 글자의 조각을 만든 글자를 다시 쓰러 간다. 다 쓰면 작성 화면이 바로 폰트를 다시 조합해 미리보기로 보낸다. */
    private fun rewrite() {
        rewriteButton.enabledLook(false)
        val app = application as SongeulkkolApp
        val project = app.project(key)
        project.saveQueue.rewriteChars(touched.joinToString("")) { result ->
            rewriteButton.enabledLook(touched.isNotEmpty())
            if (isDestroyed) return@rewriteChars
            val list = result.getOrNull()?.toList().orEmpty()
            if (list.isEmpty() || !project.beginFix(list, "다시 쓰기")) {
                Toast.makeText(this, "다시 쓸 글자를 정하지 못했어요. 잠시 뒤 다시 눌러 주세요.", Toast.LENGTH_SHORT).show()
                return@rewriteChars
            }
            finish()
        }
    }

    override fun onDestroy() {
        if (isFinishing) reviewDir.deleteRecursively()
        super.onDestroy()
    }

    private companion object {
        const val STATE_TOUCHED = "touched"
    }
}
