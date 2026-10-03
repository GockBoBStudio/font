package app.songeulkkol.ui

import android.content.Context
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.widget.FrameLayout
import android.widget.TextView
import kotlin.math.abs

/**
 * 왼쪽으로 밀면 뒤의 「삭제」가 드러나는 카드(시안 1a). 가로로 끌 때만 터치를 가져가므로 세로 스크롤과 카드 누르기는 그대로 동작한다.
 * 밀린 채로 두면 삭제 면이 열린 상태로 머문다. 삭제 면을 누르면 [onDelete].
 */
class SwipeCard(context: Context, private val card: View, private val onDelete: () -> Unit) : FrameLayout(context) {
    private val openWidth = context.dp(128).toFloat()
    private val slop = ViewConfiguration.get(context).scaledTouchSlop
    private var downX = 0f
    private var downY = 0f
    private var startTranslation = 0f
    private var dragging = false

    init {
        clipToOutline = true
        background = context.roundRect(Theme.ACCENT, 20f)
        val delete = TextView(context).apply {
            text = "삭제"
            setTextColor(android.graphics.Color.WHITE)
            typeface = context.dodum(bold = true)
            textSize = 18f
            gravity = Gravity.CENTER
            setOnClickListener { close(); onDelete() }
        }
        addView(delete, LayoutParams(context.dp(140), LayoutParams.MATCH_PARENT, Gravity.END))
        addView(card, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT))
    }

    val isOpen get() = card.translationX < -1f

    fun close() = card.animate().translationX(0f).setDuration(160).start()

    override fun onInterceptTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                downX = e.rawX
                downY = e.rawY
                startTranslation = card.translationX
                dragging = false
            }
            MotionEvent.ACTION_MOVE -> {
                val dx = e.rawX - downX
                if (!dragging && abs(dx) > slop && abs(dx) > abs(e.rawY - downY)) {
                    dragging = true
                    parent?.requestDisallowInterceptTouchEvent(true)
                }
            }
        }
        // 열려 있을 때 카드를 누르면 누른 동작 대신 닫기만 한다.
        return dragging
    }

    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_MOVE -> if (dragging) card.translationX = (startTranslation + e.rawX - downX).coerceIn(-openWidth, 0f)
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> if (dragging) {
                dragging = false
                card.animate().translationX(if (card.translationX < -openWidth / 2) -openWidth else 0f).setDuration(160).start()
            }
        }
        return dragging || e.actionMasked == MotionEvent.ACTION_DOWN
    }
}
