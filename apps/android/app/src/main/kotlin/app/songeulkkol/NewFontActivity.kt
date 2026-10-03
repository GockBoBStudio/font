package app.songeulkkol

import android.content.Intent
import android.graphics.Color
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.Drawable
import android.graphics.drawable.LayerDrawable
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import app.songeulkkol.capture.SampleSpec
import app.songeulkkol.ui.Theme
import app.songeulkkol.ui.Toolbar
import app.songeulkkol.ui.batang
import app.songeulkkol.ui.dp
import app.songeulkkol.ui.enabledLook
import app.songeulkkol.ui.isTablet
import app.songeulkkol.ui.label
import app.songeulkkol.ui.outlineButton
import app.songeulkkol.ui.primaryButton
import app.songeulkkol.ui.roundRect

/**
 * 새 글씨체 이름 입력(시안 1b). 원고지 칸에 이름이 채워지고, 시작 버튼은 도구줄에 있어 키보드에 가리지 않는다.
 * 입력은 보이지 않는 EditText가 받고 칸은 보여 주기만 한다. 이름은 나중에 바꿀 수 있어야 하지만 바꾸기 화면은 아직 없다.
 */
class NewFontActivity : ComponentActivity() {
    /** 화면 좌우 안쪽 여백(태블릿이 더 넓다). */
    private val pad by lazy { dp(if (isTablet) 64 else 24) }
    private lateinit var input: EditText
    private lateinit var cellsRow: LinearLayout
    private lateinit var counter: TextView
    private lateinit var start: android.widget.Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val max = FontLibrary.MAX_NAME
        input = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT
            imeOptions = EditorInfo.IME_ACTION_DONE
            filters = arrayOf(android.text.InputFilter.LengthFilter(max))
            // 칸이 입력을 보여 주므로 이 뷰는 화면에 보이지 않게 둔다(키보드·IME 조합은 그대로 받는다).
            alpha = 0f
            addTextChangedListener(object : android.text.TextWatcher {
                override fun afterTextChanged(s: android.text.Editable?) = refresh()
                override fun beforeTextChanged(s: CharSequence?, st: Int, c: Int, a: Int) {}
                override fun onTextChanged(s: CharSequence?, st: Int, b: Int, c: Int) {}
            })
            setOnEditorActionListener { _, _, _ -> begin(); true }
        }
        val back = outlineButton("닫기") { finish() }
        start = primaryButton("시작하기") { begin() }
        val toolbar = Toolbar(this)
        toolbar.row(72, listOf(back), listOf(start), divider = true, center = label("새 글씨체", 18f, serif = true, bold = true))

        cellsRow = LinearLayout(this).apply { background = roundRect(Color.TRANSPARENT, 0f, Theme.GRID, 2f) }
        counter = label("", 14f, Theme.SUB)
        val refs = SampleSpec.aiReferences.map { it.character }
        val total = refs.size
        // 참고 글자 칸은 시안 크기(40dp)로 두고, 한 줄에 들어가는 만큼만 보여 준다(남은 글자는 「외 N자」).
        val refCell = dp(40)
        val cardInner = resources.displayMetrics.widthPixels - pad - dp(24) - dp(48)
        val shown = refs.take(((cardInner - dp(72)) / (refCell + dp(4))).coerceIn(1, 12))
        val refRow = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            shown.forEach { c ->
                addView(
                    label(c, 22f, Theme.FAINT).apply {
                        gravity = Gravity.CENTER
                        background = roundRect(Color.TRANSPARENT, 0f, Theme.GRID_SOFT, 1f)
                    },
                    LinearLayout.LayoutParams(refCell, refCell).apply { marginEnd = dp(4) },
                )
            }
            if (total > shown.size) addView(label("외 ${total - shown.size}자", 14f, Theme.SUB).apply { setPadding(dp(6), 0, 0, 0) })
        }
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, dp(56), dp(24), 0)
            addView(label("1 / 4 · 이름 정하기", 15f, Theme.SUB))
            addView(label("글씨체 이름을\n먼저 적어 주세요", 34f, serif = true, bold = true).apply { setLineSpacing(0f, 1.2f) }, LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(16) })
            addView(cellsRow, LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(32) })
            addView(counter, LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(14) })
            addView(
                LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    background = roundRect(Theme.SURFACE, 16f, Theme.LINE)
                    setPadding(dp(24), dp(22), dp(24), dp(22))
                    addView(label("다음 화면에서 펜으로 ${total}자를 써요. 나머지 글자는 AI가 만들어요.", 16f, Theme.INK).apply { setLineSpacing(0f, 1.3f) })
                    addView(refRow, LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(14) })
                },
                LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(32); marginEnd = dp(24) },
            )
            addView(input, LinearLayout.LayoutParams(1, 1))
        }
        setContentView(
            LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundColor(Theme.BG)
                padForSystemBars()
                addView(toolbar, LinearLayout.LayoutParams(-1, -2))
                addView(content, LinearLayout.LayoutParams(-1, 0, 1f))
            },
        )
        content.setOnClickListener { focusInput() }
        cellsRow.setOnClickListener { focusInput() }
        refresh()
        input.post { focusInput() }
    }

    private fun focusInput() {
        input.requestFocus()
        getSystemService(android.view.inputmethod.InputMethodManager::class.java).showSoftInput(input, 0)
    }

    /** 커서 칸(시안 1b): 칸 테두리 안쪽에 얇은 빨간 세로 막대만 둔다. */
    private fun cursorCell(outline: Drawable, cell: Int): Drawable {
        val barHeight = (cell * CURSOR_HEIGHT).toInt()
        val inset = (cell * CURSOR_INSET).toInt()
        val bar = ColorDrawable(Theme.ACCENT)
        return LayerDrawable(arrayOf(outline, bar)).apply {
            setLayerInset(1, inset, (cell - barHeight) / 2, cell - inset - dp(3), (cell - barHeight) / 2)
        }
    }

    private fun refresh() {
        val max = FontLibrary.MAX_NAME
        val typed = input.text.toString()
        val chars = typed.codePoints().toArray().map { String(Character.toChars(it)) }
        // 칸이 화면 폭을 넘지 않게 줄인다(긴 이름도 커서가 보이게).
        val count = maxOf(7, chars.size + 1)
        val available = resources.displayMetrics.widthPixels - pad - dp(24) - dp(8)
        val cell = minOf(dp(60), available / count)
        cellsRow.removeAllViews()
        // 이름 칸은 최대 7칸까지만 보이고, 더 길면 칸을 늘린다(마지막 빈칸에 커서).
        for (i in 0 until count) {
            val box = TextView(this).apply {
                gravity = Gravity.CENTER
                typeface = batang(true)
                setTextSize(android.util.TypedValue.COMPLEX_UNIT_SP, 34f)
                setTextColor(Theme.INK)
                text = chars.getOrNull(i) ?: ""
                val outline = roundRect(Color.TRANSPARENT, 0f, Theme.GRID_SOFT, 1f)
                background = if (i == chars.size) cursorCell(outline, cell) else outline
            }
            cellsRow.addView(box, LinearLayout.LayoutParams(cell, cell))
        }
        counter.text = "${chars.size} / ${max}자 · 나중에 바꿀 수 있어요"
        start.enabledLook(typed.isNotBlank())
    }

    private fun begin() {
        val name = input.text.toString().trim()
        if (name.isEmpty()) return
        val entry = (application as SongeulkkolApp).library.add(name)
        startActivity(Intent(this, CaptureActivity::class.java).putExtra(SongeulkkolApp.EXTRA_PROJECT, entry.id))
        finish()
    }
}

// 시안 1b의 84dp 칸 안에서 커서 막대의 높이(52)와 왼쪽 여백(14) 비율.
private const val CURSOR_HEIGHT = 52f / 84
private const val CURSOR_INSET = 14f / 84
