package app.songeulkkol.ui

import android.graphics.Canvas
import android.graphics.ColorFilter
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.drawable.Drawable

/** 줄 공책 배경: `lineHeightPx`마다 가로줄을 긋는다(첫 줄은 `topPx`부터). */
class Ruled(private val lineHeightPx: Int, private val topPx: Int, private val color: Int = Theme.GRID_SOFT) : Drawable() {
    private val paint = Paint().apply { this.color = this@Ruled.color; strokeWidth = 1f }

    override fun draw(canvas: Canvas) {
        var y = (bounds.top + topPx + lineHeightPx).toFloat()
        while (y < bounds.bottom) {
            canvas.drawLine(bounds.left.toFloat(), y, bounds.right.toFloat(), y, paint)
            y += lineHeightPx
        }
    }

    override fun setAlpha(alpha: Int) {}
    override fun setColorFilter(colorFilter: ColorFilter?) {}
    @Deprecated("Deprecated in Java")
    override fun getOpacity() = PixelFormat.TRANSLUCENT
}
