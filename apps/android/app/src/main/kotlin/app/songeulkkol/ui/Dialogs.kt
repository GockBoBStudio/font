package app.songeulkkol.ui

import android.app.Dialog
import android.content.Context
import android.graphics.Color
import android.graphics.drawable.ColorDrawable
import android.text.InputFilter
import android.text.InputType
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.Window
import android.view.WindowManager
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout

/**
 * 시안의 대화상자: 화면 위쪽에 띄운다(펜을 쥔 손이 아래쪽에 닿으므로 버튼도 위쪽에 둔다).
 * `positive`가 `null`이면 확인 버튼 하나만 둔다.
 */
fun Context.showTopDialog(
    message: String,
    title: String? = null,
    negative: String? = null,
    positive: String = "확인",
    extra: View? = null,
    onPositive: () -> Unit = {},
): Dialog {
    val dialog = Dialog(this)
    dialog.requestWindowFeature(Window.FEATURE_NO_TITLE)
    val panel = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = roundRect(Theme.SURFACE, 24f)
        setPadding(dp(28), dp(28), dp(28), dp(20))
        title?.let { addView(label(it, 22f, serif = true, bold = true), LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(10) }) }
        if (message.isNotEmpty()) addView(label(message, 16f, Theme.SUB).apply { setLineSpacing(0f, 1.3f) }, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(20) })
        extra?.let { addView(it, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(20) }) }
        val buttons = LinearLayout(context).apply { gravity = Gravity.END }
        negative?.let { buttons.addView(outlineButton(it, 52) { dialog.dismiss() }, LinearLayout.LayoutParams(-2, dp(52)).apply { marginEnd = dp(10) }) }
        buttons.addView(primaryButton(positive, 52) { dialog.dismiss(); onPositive() })
        addView(buttons, LinearLayout.LayoutParams(-1, -2))
    }
    dialog.setContentView(panel)
    dialog.window?.apply {
        setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
        val width = minOf(dp(600), resources.displayMetrics.widthPixels - dp(32))
        setLayout(width, ViewGroup.LayoutParams.WRAP_CONTENT)
        setGravity(Gravity.TOP or Gravity.CENTER_HORIZONTAL)
        attributes = attributes.apply { y = dp(96) }
        addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
        setDimAmount(0.45f)
    }
    dialog.show()
    return dialog
}

/** 글씨체 이름 입력 대화상자(시안 위쪽 대화상자). 비어 있거나 그대로면 [onDone]을 부르지 않는다. */
fun Context.showRenameDialog(current: String, maxLength: Int, onDone: (String) -> Unit): Dialog {
    val input = EditText(this).apply {
        setText(current)
        setSelection(current.length)
        filters = arrayOf(InputFilter.LengthFilter(maxLength))
        maxLines = 1
        inputType = InputType.TYPE_CLASS_TEXT
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 22f)
        setTextColor(Theme.INK)
        typeface = batang(true)
    }
    return showTopDialog("", title = "글씨체 이름", negative = "취소", positive = "바꾸기", extra = input) {
        val name = input.text.toString().trim()
        if (name.isNotEmpty() && name != current) onDone(name)
    }
}

/** 위쪽에 뜨는 메뉴(시안 1k). 항목마다 제목과 보조 설명이 있고, 누르면 닫고 동작한다. `anchor`가 있으면 그 버튼 아래에 연다. */
fun Context.showTopMenu(items: List<Triple<String, String, () -> Unit>>, anchor: View? = null): Dialog {
    lateinit var dialog: Dialog
    val panel = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        items.forEach { (title, sub, action) ->
            addView(
                LinearLayout(context).apply {
                    orientation = LinearLayout.VERTICAL
                    setPadding(dp(18), dp(16), dp(18), dp(16))
                    addView(label(title, 17f, bold = true))
                    addView(label(sub, 14f, Theme.SUB))
                    setOnClickListener { dialog.dismiss(); action() }
                },
                LinearLayout.LayoutParams(-1, -2),
            )
        }
    }
    return showPopover(panel, anchor, 420, padding = 10).also { dialog = it }
}

/** 도구줄 버튼 아래 여백: 버튼 아래 도구줄 여백(12dp)을 지나 도구줄 밖에서 열리게 한다. */
private const val GAP_BELOW_ANCHOR = 20

/**
 * 앵커 팝오버(시안 1j·1k): `anchor` 버튼 바로 아래에 오른쪽 끝을 맞춰 연다(화면 밖으로는 나가지 않는다).
 * `anchor`가 없으면 화면 위 가운데. 바깥을 누르면 닫힌다.
 */
fun Context.showPopover(content: View, anchor: View?, maxWidthDp: Int, padding: Int = 24): Dialog {
    val dialog = Dialog(this)
    dialog.requestWindowFeature(Window.FEATURE_NO_TITLE)
    val panel = FrameLayout(this).apply {
        background = roundRect(Theme.SURFACE, 20f, Theme.LINE)
        setPadding(dp(padding), dp(padding), dp(padding), dp(padding))
        addView(content, FrameLayout.LayoutParams(-1, -2))
    }
    dialog.setContentView(panel)
    val at = IntArray(2).also { anchor?.getLocationOnScreen(it) }
    val belowAnchor = at[1] + (anchor?.height ?: 0) + dp(GAP_BELOW_ANCHOR)
    dialog.window?.apply {
        setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
        val screenWidth = resources.displayMetrics.widthPixels
        val width = minOf(dp(maxWidthDp), screenWidth - dp(32))
        setLayout(width, ViewGroup.LayoutParams.WRAP_CONTENT)
        if (anchor == null) {
            setGravity(Gravity.TOP or Gravity.CENTER_HORIZONTAL)
            attributes = attributes.apply { y = dp(96) }
        } else {
            setGravity(Gravity.TOP or Gravity.START)
            attributes = attributes.apply {
                x = (at[0] + anchor.width - width).coerceIn(dp(16), screenWidth - width - dp(16))
                y = belowAnchor
            }
        }
        addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
        setDimAmount(0.3f)
    }
    dialog.show()
    if (anchor != null) {
        // 창 y의 기준(상태 표시줄 등)이 기기마다 달라서, 실제 위치를 재서 버튼 바로 아래로 맞춘다.
        panel.post {
            val actual = IntArray(2).also(panel::getLocationOnScreen)[1]
            dialog.window?.let { w -> w.attributes = w.attributes.apply { y += belowAnchor - actual } }
        }
    }
    return dialog
}
