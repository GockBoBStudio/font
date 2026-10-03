package app.songeulkkol.ui

import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.content.res.ResourcesCompat
import app.songeulkkol.R

/**
 * 개편 시안(손글꼴 UIUX)의 색·글꼴·공용 뷰. 화면은 코드로 뷰를 만든다.
 * 규칙: 누를 수 있는 요소는 화면 위쪽 도구줄에만 둔다(아래쪽은 펜을 쥔 손바닥이 닿는다).
 */
object Theme {
    val BG = Color.parseColor("#F4EEE2")
    val SURFACE = Color.parseColor("#FBF8F1")
    val LINE = Color.parseColor("#DDD2BF")
    val OUTLINE = Color.parseColor("#CFC3AE")
    val ACCENT = Color.parseColor("#B23A26")
    val INK = Color.parseColor("#2A2520")
    val SUB = Color.parseColor("#6B6157")
    val FAINT = Color.parseColor("#8A7F72")
    val OK = Color.parseColor("#3C8A55")
    /** 진행 막대·고리의 빈 부분. */
    val TRACK = Color.parseColor("#E6DDCC")
    val SELECTED_BG = Color.parseColor("#F3DDD5")
    /** 원고지 칸 선(강조색 반투명). */
    val GRID = Color.argb(115, 178, 58, 38)
    val GRID_SOFT = Color.argb(77, 178, 58, 38)

    /** 초·중·종성 역할 색(시안). AI 입력 비트맵은 항상 검정으로 그리므로 색을 바꿔도 생성 결과에 영향이 없다. */
    val ROLE_L = Color.parseColor("#2F6DB5")
    val ROLE_V = Color.parseColor("#C2412D")
    val ROLE_T = Color.parseColor("#3C8A55")
}

fun Context.dp(v: Float): Int = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, resources.displayMetrics).toInt()
fun Context.dp(v: Int): Int = dp(v.toFloat())

/** 태블릿(최소 폭 600dp 이상)이면 도구줄 한 줄·열 수 많음. */
val Context.isTablet: Boolean get() = resources.configuration.smallestScreenWidthDp >= 600

fun Context.batang(bold: Boolean = true): Typeface =
    ResourcesCompat.getFont(this, if (bold) R.font.gowunbatang_bold else R.font.gowunbatang_regular) ?: Typeface.SERIF

fun Context.dodum(bold: Boolean = false): Typeface {
    val base = ResourcesCompat.getFont(this, R.font.gowundodum_regular) ?: Typeface.SANS_SERIF
    return if (bold) Typeface.create(base, Typeface.BOLD) else base
}

fun Context.label(
    text: CharSequence,
    sp: Float = 16f,
    color: Int = Theme.INK,
    bold: Boolean = false,
    serif: Boolean = false,
): TextView = TextView(this).apply {
    this.text = text
    setTextSize(TypedValue.COMPLEX_UNIT_SP, sp)
    setTextColor(color)
    typeface = if (serif) batang(bold) else dodum(bold)
}

fun Context.roundRect(fill: Int, radiusDp: Float = 12f, strokeColor: Int? = null, strokeDp: Float = 1f) = GradientDrawable().apply {
    setColor(fill)
    cornerRadius = dp(radiusDp).toFloat()
    if (strokeColor != null) setStroke(dp(strokeDp).coerceAtLeast(1), strokeColor)
}

private fun Context.baseButton(text: String, sp: Float, bold: Boolean, color: Int, background: GradientDrawable): Button = Button(this).apply {
    this.text = text
    setTextSize(TypedValue.COMPLEX_UNIT_SP, sp)
    setTextColor(color)
    typeface = dodum(bold)
    isAllCaps = false
    stateListAnimator = null
    minWidth = 0
    minimumWidth = 0
    minHeight = 0
    minimumHeight = 0
    setPadding(dp(16), 0, dp(16), 0)
    this.background = background
    gravity = Gravity.CENTER
}

/** 흰 바탕 외곽선 버튼(보조 동작). */
fun Context.outlineButton(text: String, heightDp: Int = 48, sp: Float = 16f, action: () -> Unit): Button =
    baseButton(text, sp, false, Theme.INK, roundRect(Theme.SURFACE, 12f, Theme.OUTLINE)).apply {
        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(heightDp))
        setOnClickListener { action() }
    }

/** 강조색 채움 버튼(화면의 주 동작, 도구줄 오른쪽 끝). */
fun Context.primaryButton(text: String, heightDp: Int = 48, sp: Float = 16f, action: () -> Unit): Button =
    baseButton(text, sp, true, Color.WHITE, roundRect(Theme.ACCENT, 12f)).apply {
        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(heightDp))
        setPadding(dp(22), 0, dp(22), 0)
        setOnClickListener { action() }
    }

/** 글자 하나를 담는 작은 정사각 버튼(‹, −, + 등). */
fun Context.squareButton(glyph: String, sizeDp: Int = 48, sp: Float = 20f, action: () -> Unit): Button =
    outlineButton(glyph, sizeDp, sp, action).apply {
        layoutParams = LinearLayout.LayoutParams(dp(sizeDp), dp(sizeDp))
        setPadding(0, 0, 0, 0)
    }

/** 글자만 있는 버튼(‘모두 해제’ 같은 보조 동작). */
fun Context.textButton(text: String, color: Int = Theme.ACCENT, action: () -> Unit): Button =
    baseButton(text, 15f, false, color, GradientDrawable().apply { setColor(Color.TRANSPARENT) }).apply {
        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, dp(44))
        setOnClickListener { action() }
    }

/** 눌렀을 때 흐려지는 비활성 표현. 모든 버튼에 같은 규칙을 쓴다. */
fun Button.enabledLook(enabled: Boolean) {
    isEnabled = enabled
    alpha = if (enabled) 1f else 0.4f
}

/** 가로줄 도구줄. 제목은 가운데 남는 폭을 차지한다. */
class Toolbar(context: Context) : LinearLayout(context) {
    init {
        orientation = VERTICAL
        setBackgroundColor(Theme.SURFACE)
    }

    /** 한 줄을 만들어 붙인다. 앞에서부터 `left`, 가운데 남는 폭, 뒤에서부터 `right`. */
    fun row(
        heightDp: Int,
        left: List<View>,
        right: List<View>,
        divider: Boolean = false,
        /** 있으면 남는 폭의 가운데에 둔다(제목처럼 버튼 사이 가운데 정렬). */
        center: View? = null,
        /** `left`의 뷰들이 한 줄 폭을 같게 나눠 쓴다(`right`와 가운데는 쓰지 않는다). */
        equalWidth: Boolean = false,
    ): LinearLayout {
        val c = context
        val row = LinearLayout(c).apply {
            gravity = Gravity.CENTER_VERTICAL
            setPadding(c.dp(12), 0, c.dp(12), 0)
        }
        fun add(v: View) = row.addView(v, (v.layoutParams as? LinearLayout.LayoutParams ?: LinearLayout.LayoutParams(-2, -2)).apply { marginEnd = c.dp(8) })
        if (equalWidth) {
            left.forEachIndexed { i, v ->
                row.addView(v, LinearLayout.LayoutParams(0, c.dp(48), 1f).apply { if (i < left.lastIndex) marginEnd = c.dp(8) })
            }
        } else {
            left.forEach(::add)
            val middle = center?.let { FrameLayout(c).apply { addView(it, FrameLayout.LayoutParams(-2, -2, Gravity.CENTER)) } } ?: View(c)
            row.addView(middle, LinearLayout.LayoutParams(0, if (center != null) -1 else 1, 1f))
        }
        if (!equalWidth) right.forEach(::add)
        addView(row, LayoutParams(LayoutParams.MATCH_PARENT, c.dp(heightDp)))
        if (divider) addView(View(c).apply { setBackgroundColor(Theme.LINE) }, LayoutParams(LayoutParams.MATCH_PARENT, 1))
        return row
    }
}

/** 제목(바탕체)과 그 아래 작은 부제를 세로로 묶는다. */
fun Context.titleBlock(title: String, sub: String? = null, subColor: Int = Theme.SUB): Triple<LinearLayout, TextView, TextView?> {
    val t = label(title, 17f, serif = true, bold = true).apply { maxLines = 1 }
    val s = sub?.let { label(it, 13f, subColor) }
    val box = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        addView(t)
        s?.let(::addView)
    }
    return Triple(box, t, s)
}
