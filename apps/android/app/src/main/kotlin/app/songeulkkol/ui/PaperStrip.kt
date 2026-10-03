package app.songeulkkol.ui

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.util.SparseArray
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
    private val plainFace = context.dodum()
    private var animator: ValueAnimator? = null
    /** 쓴 칸의 획 썸네일(칸 번호별). 쓴 칸인데 아직 없으면 빈 칸으로 둔다. */
    private val thumbs = SparseArray<Bitmap>()
    private val bitmapPaint = Paint(Paint.FILTER_BITMAP_FLAG)
    private val src = android.graphics.Rect()
    private val dst = RectF()

    /** 한 줄에 보이는 칸 수(태블릿 11, 폰 5). 칸 크기는 폭에서 정한다. */
    var visibleCells = if (context.isTablet) 11 else 5

    fun show(chars: List<String>, written: Set<Int>, index: Int, animate: Boolean) {
        this.chars = chars
        this.written = written
        val moved = index != this.index
        this.index = index
        // 멀어진 칸의 비트맵은 놓는다(보이는 범위만 다시 읽는다).
        for (k in thumbs.size() - 1 downTo 0) if (abs(thumbs.keyAt(k) - index) > THUMB_KEEP) thumbs.removeAt(k)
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

    /** `bitmap`이 `null`이면 그 칸의 썸네일을 지운다. */
    fun setThumb(index: Int, bitmap: Bitmap?) {
        if (bitmap == null) thumbs.remove(index) else thumbs.put(index, bitmap)
        invalidate()
    }

    private companion object {
        const val THUMB_KEEP = 8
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
            val thumb = thumbs.get(i)?.takeIf { i in written }
            // 쓴 칸은 획 썸네일로, 읽기 전이면 빈 칸으로 둔다. 지금 칸은 흐린 글자 위에 겹쳐 그린다.
            if (i in written && i != index) {
                if (thumb != null) drawThumb(canvas, thumb, c, alpha)
                continue
            }
            text.color = Theme.INK
            text.alpha = (alpha * (if (i == index) 0.25f else 0.3f)).roundToInt()
            text.typeface = plainFace
            text.textSize = c * 0.72f
            canvas.drawText(ch, rect.centerX(), rect.centerY() - (text.ascent() + text.descent()) / 2, text)
            if (thumb != null) drawThumb(canvas, thumb, c, alpha)
        }
        rect.set(cx - c / 2, top, cx + c / 2, top + c)
        canvas.drawRect(rect, halo)
        canvas.drawRect(rect, current)
    }

    /** `rect`(칸) 안쪽에 썸네일을 그린다. 칸 가장자리 10%는 비워 칸 선과 겹치지 않게 한다. */
    private fun drawThumb(canvas: Canvas, bitmap: Bitmap, c: Float, alpha: Int) {
        val inset = c * 0.1f
        src.set(0, 0, bitmap.width, bitmap.height)
        bitmapPaint.alpha = alpha
        dst.set(rect.left + inset, rect.top + inset, rect.right - inset, rect.bottom - inset)
        canvas.drawBitmap(bitmap, src, dst, bitmapPaint)
    }

    override fun onDetachedFromWindow() {
        animator?.cancel()
        super.onDetachedFromWindow()
    }
}
