package app.songeulkkol.ui

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.view.View
import android.view.animation.PathInterpolator
import kotlin.math.abs
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * 한 줄 원고지(시안 1c). 지금 쓸 글자가 늘 가운데 빨간 칸에 오고, 글자를 옮기면 줄이 옆으로 밀린다.
 * 보여 주기만 한다(누를 요소 없음). 쓴 글자는 진하게, 아직 안 쓴 글자는 흐리게, 마지막 글자 뒤는 빈칸이다.
 * 쓰기 영역은 이 줄이 아니라 아래 캔버스다. 글씨체는 아직 없으므로 UI 글꼴로 그린다.
 */
class PaperStrip(context: Context) : View(context) {
    private var chars: List<String> = emptyList()
    private var written: Set<Int> = emptySet()
    private var index = 0
    /** 화면에 그리는 위치(애니메이션 중에는 소수). */
    private var pos = 0f

    private val grid = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = context.dp(1) / 2f
        color = Theme.GRID
    }
    private val current = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = context.dp(2).toFloat()
        color = Theme.ACCENT
    }
    private val halo = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = context.dp(4).toFloat()
        color = Color.argb(38, 178, 58, 38)
    }
    private val text = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
    }
    private val rect = RectF()
    private val boldFace = context.batang(bold = true)
    private val plainFace = context.dodum()
    private var animator: ValueAnimator? = null

    /** 한 줄에 보이는 칸 수(태블릿 11, 폰 5). 칸 크기는 폭에서 정한다. */
    var visibleCells = if (context.isTablet) 11 else 5

    fun show(chars: List<String>, written: Set<Int>, index: Int, animate: Boolean) {
        this.chars = chars
        this.written = written
        val moved = index != this.index
        this.index = index
        if (!moved) {
            if (animator?.isRunning != true) pos = index.toFloat()
            invalidate()
            return
        }
        animator?.cancel()
        if (animate) {
            animator = ValueAnimator.ofFloat(pos, index.toFloat()).apply {
                duration = 380
                interpolator = PathInterpolator(0.3f, 0.7f, 0.2f, 1f)
                addUpdateListener { pos = it.animatedValue as Float; invalidate() }
                start()
            }
        } else {
            pos = index.toFloat()
        }
        invalidate()
    }

    private val cell get() = min(context.dp(54).toFloat(), width.toFloat() / visibleCells)

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val w = MeasureSpec.getSize(widthMeasureSpec)
        val c = min(context.dp(54).toFloat(), w.toFloat() / visibleCells)
        setMeasuredDimension(w, (c + context.dp(20)).roundToInt())
    }

    override fun onDraw(canvas: Canvas) {
        val c = cell
        val cx = width / 2f
        val top = (height - c) / 2f
        val half = visibleCells / 2 + 1
        val from = (pos - half).toInt() - 1
        val to = (pos + half).toInt() + 1
        for (i in from..to) {
            val left = cx + (i - pos) * c - c / 2
            // 가장자리로 갈수록 흐려진다.
            val fade = (1f - (abs(i - pos) / (visibleCells / 2f + 0.5f)).coerceIn(0f, 1f) * 0.85f)
            val alpha = (fade * 255).roundToInt()
            rect.set(left, top, left + c, top + c)
            grid.alpha = (alpha * if (i in chars.indices) 1f else 0.6f).roundToInt()
            canvas.drawRect(rect, grid)
            val ch = chars.getOrNull(i) ?: continue
            if (i in written && i != index) {
                text.color = Theme.INK
                text.alpha = alpha
                text.typeface = boldFace
            } else {
                text.color = Theme.INK
                text.alpha = (alpha * (if (i == index) 0.25f else 0.3f)).roundToInt()
                text.typeface = plainFace
            }
            text.textSize = c * 0.72f
            canvas.drawText(ch, rect.centerX(), rect.centerY() - (text.ascent() + text.descent()) / 2, text)
        }
        rect.set(cx - c / 2, top, cx + c / 2, top + c)
        canvas.drawRect(rect, halo)
        canvas.drawRect(rect, current)
    }

    override fun onDetachedFromWindow() {
        animator?.cancel()
        super.onDetachedFromWindow()
    }
}
