package app.songeulkkol

import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.view.Gravity
import android.widget.Button
import android.widget.GridLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import app.songeulkkol.capture.GeneratedFont
import java.io.File

/**
 * AI가 만든 조각을 새로 맞춘 글자를 한눈에 보고 잘못된 것을 누르는 검수 화면(AI 만들기의 마지막 확인).
 *
 * 글자는 AI가 만든 음절 그대로가 아니라 초·중·종성 조각을 다른 글자의 것과 맞춘 것이라, 조각 분리가 틀리면 어색하게 보인다.
 * 누른 글자가 하나도 없으면 「폰트 만들기」, 있으면 「수정하기」다. 수정하기는 누른 글자의 초·중·종성 조각을 만든 글자를 다시 쓰게 하고
 * (`SaveQueue.rewriteChars`), 다 쓰고 나면 다시 검수하지 않고 곧바로 폰트를 만든다(`CaptureActivity.finishFix`).
 */
class ReviewActivity : ComponentActivity() {
    private lateinit var font: GeneratedFont
    private lateinit var chars: List<String>
    private val touched = linkedSetOf<String>()
    private lateinit var action: Button
    private val cells = mutableMapOf<String, TextView>()
    private val kind by lazy {
        intent.getStringExtra(SongeulkkolApp.EXTRA_PROJECT)?.let(SongeulkkolApp.Kind::valueOf) ?: SongeulkkolApp.Kind.AI
    }
    private val reviewDir get() = File(cacheDir, "review")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = application as SongeulkkolApp
        // 프로세스가 다시 시작돼 결과가 없으면 닫는다. 작성 화면에서 다시 만들면 된다.
        font = app.preview ?: return finish()
        val text = app.reviewChars ?: return finish()
        chars = text.codePoints().toArray().map { String(Character.toChars(it)) }
        title = "글자 검수"
        // 조각을 못 떼 만들지 못한 글자는 시스템 글꼴로 멀쩡히 보이므로 처음부터 표시해 둔다. 수정하기가 그 조각의 출처 글자를 다시 쓰게 한다.
        val mapped = font.report?.mapped
        val saved = savedInstanceState?.getStringArrayList(STATE_TOUCHED)
        if (saved != null) touched.addAll(saved) else if (mapped != null) touched.addAll(chars.filter { it !in mapped })

        val dp = resources.displayMetrics.density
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

        val guide = TextView(this).apply {
            this.text = "조각을 새로 맞춘 글자 ${chars.size}자예요. 모양이 이상한 글자를 눌러 표시하세요. 만들지 못한 글자는 처음부터 표시했어요. 표시한 글자가 없으면 바로 폰트를 만들어요."
            textSize = 14f
        }
        val grid = GridLayout(this).apply { columnCount = COLUMNS }
        for (c in chars) {
            val cell = TextView(this).apply {
                this.text = c
                textSize = 34f
                gravity = Gravity.CENTER
                this.typeface = typeface
                setOnClickListener { toggle(c) }
            }
            cells[c] = cell
            grid.addView(
                cell,
                GridLayout.LayoutParams(GridLayout.spec(GridLayout.UNDEFINED, 1f), GridLayout.spec(GridLayout.UNDEFINED, 1f)).apply {
                    width = 0
                    height = (64 * dp).toInt()
                    setMargins((2 * dp).toInt(), (2 * dp).toInt(), (2 * dp).toInt(), (2 * dp).toInt())
                },
            )
        }
        action = Button(this).apply { setOnClickListener { act() } }
        setContentView(
            LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                padForSystemBars(extra = (8 * dp).toInt())
                addView(guide, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
                addView(ScrollView(this@ReviewActivity).apply { addView(grid) }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
                addView(action, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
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

    private fun paint(c: String) {
        val on = c in touched
        cells[c]?.apply {
            setTextColor(if (on) Color.WHITE else Color.BLACK)
            background = GradientDrawable().apply {
                setColor(if (on) Color.rgb(255, 59, 48) else Color.rgb(242, 242, 247))
                cornerRadius = 6 * resources.displayMetrics.density
            }
        }
    }

    private fun refresh() {
        action.text = if (touched.isEmpty()) "폰트 만들기" else "수정하기 (${touched.size}자 표시)"
    }

    private fun act() = if (touched.isEmpty()) makeFont() else rewrite()

    /** 표시한 글자가 없다: 지금 폰트가 최종본이다. 미리보기·내보내기로 간다. */
    private fun makeFont() {
        startActivity(
            Intent(this, PreviewActivity::class.java)
                .putExtra(PreviewActivity.EXTRA_FAMILY, intent.getStringExtra(PreviewActivity.EXTRA_FAMILY) ?: "font")
                .putExtra(SongeulkkolApp.EXTRA_PROJECT, kind.name),
        )
        finish()
    }

    /** 표시한 글자의 조각을 만든 글자를 다시 쓰러 간다. 다 쓰면 작성 화면이 바로 폰트를 다시 조합해 미리보기로 보낸다. */
    private fun rewrite() {
        action.isEnabled = false
        val app = application as SongeulkkolApp
        val project = app.project(kind)
        project.saveQueue.rewriteChars(touched.joinToString("")) { result ->
            action.isEnabled = true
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
        const val COLUMNS = 6
        const val STATE_TOUCHED = "touched"
    }
}
