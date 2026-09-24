package app.songeulkkol

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.view.View
import androidx.core.graphics.withMatrix
import androidx.ink.rendering.android.canvas.CanvasStrokeRenderer
import androidx.ink.strokes.Stroke
import app.songeulkkol.capture.CellRect
import kotlin.math.min

/**
 * 작성 화면의 배경층: 음절 칸, 현재 역할 안내, 확정 획. 진행 중 획은 위에 겹친 `InProgressStrokesView`가 그린다.
 * 두 뷰는 같은 크기·위치이므로 좌표계가 같다(캔버스 좌표).
 */
class CaptureCanvasView(context: Context) : View(context) {
    private class Entry(val strokeId: String, val stroke: Stroke, val transform: Matrix)

    private val renderer = CanvasStrokeRenderer.create()
    private val strokes = mutableListOf<Entry>()
    private val border = Paint().apply {
        style = Paint.Style.STROKE
        strokeWidth = resources.displayMetrics.density
        color = Color.LTGRAY
    }
    private val guidePaint = Paint().apply { color = Color.argb(38, 255, 204, 0) }
    private val maxCellPx = 560 * resources.displayMetrics.density

    init {
        // 하드웨어 캔버스의 메시 렌더링은 Galaxy S25 Edge(Android 16)에서 획 아래로 세로 줄무늬가 번진다.
        // 소프트웨어 레이어에서는 렌더러가 경로로 그린다. 확정 획을 더할 때만 다시 그리므로 비용은 작다.
        setLayerType(LAYER_TYPE_SOFTWARE, null)
    }

    /** 음절 칸의 캔버스 좌표. 배치 전에는 비어 있다. */
    var cellRect = CellRect(0.0, 0.0, 0.0, 0.0)
        private set

    /** 음절 칸 [0,1]² 기준 역할 안내 영역. */
    var guide: CellRect? = null
        set(value) {
            field = value
            invalidate()
        }

    /** 칸 크기가 바뀌면 저장된 획을 새 칸에 맞춰 다시 그려야 한다. */
    var onCellChanged: (() -> Unit)? = null

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        val side = min(min(w * 0.8f, h * 0.8f), maxCellPx).toDouble()
        cellRect = CellRect((w - side) / 2, (h - side) / 2, side, side)
        onCellChanged?.invoke()
    }

    fun add(strokeId: String, stroke: Stroke, transform: Matrix = Matrix()) {
        strokes += Entry(strokeId, stroke, transform)
        invalidate()
    }

    fun remove(ids: Collection<String>) {
        strokes.removeAll { it.strokeId in ids }
        invalidate()
    }

    fun clear() {
        strokes.clear()
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        val c = cellRect
        if (!c.isEmpty) {
            guide?.let { g ->
                canvas.drawRect(
                    (c.left + g.left * c.width).toFloat(), (c.top + g.top * c.height).toFloat(),
                    (c.left + (g.left + g.width) * c.width).toFloat(), (c.top + (g.top + g.height) * c.height).toFloat(),
                    guidePaint,
                )
            }
            canvas.drawRect(c.left.toFloat(), c.top.toFloat(), (c.left + c.width).toFloat(), (c.top + c.height).toFloat(), border)
        }
        // 렌더러는 캔버스에 이미 적용된 획→화면 변환을 인자로도 받아 해상도를 맞춘다.
        for (e in strokes) canvas.withMatrix(e.transform) { renderer.draw(this, e.stroke, e.transform) }
    }
}
