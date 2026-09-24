package app.songeulkkol

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Typeface
import android.view.View
import androidx.core.graphics.withMatrix
import androidx.ink.rendering.android.canvas.CanvasStrokeRenderer
import androidx.ink.strokes.Stroke
import app.songeulkkol.capture.CellRect
import kotlin.math.min

/**
 * 작성 화면의 배경층: 음절 칸, 흐린 안내 글자, 현재 역할 안내, 확정 획. 진행 중 획은 위에 겹친 `InProgressStrokesView`가 그린다.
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
    private val guidePath = Path()

    /**
     * 흐린 안내 글자. 역할 영역 표(`font_core::guide`)와 같은 글꼴이다. 시스템 글꼴은 기기·사용자 설정마다 달라 영역과 어긋난다.
     * 칸 한 변을 1em으로, 가로 가운데·기준선 칸 위 0.88em에 그린다(`EmBox::DEFAULT`와 같은 세로 매핑, `scripts/gen_guide.py`).
     */
    private val ghostPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(24, 0, 0, 0)
        textAlign = Paint.Align.CENTER
        typeface = Typeface.createFromAsset(context.assets, "guide/NotoSansKR-guide.ttf")
    }
    /**
     * 음절 칸 한 변의 실제 길이. 편하게 쓰는 손글씨 한 자는 공책 줄 간격(어른용 7~8mm) 정도의 정사각형이다.
     * 화면에서는 그 크기로는 쓰기 어려워 두 배인 16mm로 둔다. 기기마다 같은 실제 크기가 되도록 물리 dpi로 바꾼다.
     */
    // 일부 기기는 xdpi를 0이나 엉뚱한 값으로 알려 주므로 그때는 논리 dpi로 대신한다.
    private val cellPx = CELL_MM / MM_PER_INCH * resources.displayMetrics.let { if (it.xdpi >= 100f) it.xdpi else it.densityDpi.toFloat() }

    init {
        // 하드웨어 캔버스의 메시 렌더링은 Galaxy S25 Edge(Android 16)에서 획 아래로 세로 줄무늬가 번진다.
        // 소프트웨어 레이어에서는 렌더러가 경로로 그린다. 확정 획을 더할 때만 다시 그리므로 비용은 작다.
        setLayerType(LAYER_TYPE_SOFTWARE, null)
    }

    /** 음절 칸의 캔버스 좌표. 배치 전에는 비어 있다. */
    var cellRect = CellRect(0.0, 0.0, 0.0, 0.0)
        private set

    /** 흐리게 보여 줄 안내 음절. */
    var ghost: String? = null
        set(value) {
            field = value
            invalidate()
        }

    /** 음절 칸 [0,1]² 기준 현재 역할의 구역(`RoleGuide`). */
    var guide: List<CellRect> = emptyList()
        set(value) {
            field = value
            invalidate()
        }

    /** 칸 크기가 바뀌면 저장된 획을 새 칸에 맞춰 다시 그려야 한다. */
    var onCellChanged: (() -> Unit)? = null

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        val side = min(min(w * 0.8f, h * 0.8f), cellPx).toDouble()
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
            ghost?.let {
                ghostPaint.textSize = c.width.toFloat()
                canvas.drawText(it, (c.left + c.width / 2).toFloat(), (c.top + GHOST_BASELINE * c.height).toFloat(), ghostPaint)
            }
            // 구역들은 칸을 겹침 없이 나누므로 이어 붙여 한 번에 칠한다(섞임 배치 중성의 ㄱ자 구역).
            guidePath.rewind()
            for (g in guide) {
                guidePath.addRect(
                    (c.left + g.left * c.width).toFloat(), (c.top + g.top * c.height).toFloat(),
                    (c.left + (g.left + g.width) * c.width).toFloat(), (c.top + (g.top + g.height) * c.height).toFloat(),
                    Path.Direction.CW,
                )
            }
            canvas.drawPath(guidePath, guidePaint)
            canvas.drawRect(c.left.toFloat(), c.top.toFloat(), (c.left + c.width).toFloat(), (c.top + c.height).toFloat(), border)
        }
        // 렌더러는 캔버스에 이미 적용된 획→화면 변환을 인자로도 받아 해상도를 맞춘다.
        for (e in strokes) canvas.withMatrix(e.transform) { renderer.draw(this, e.stroke, e.transform) }
    }

    private companion object {
        const val CELL_MM = 16f
        const val MM_PER_INCH = 25.4f

        /** 기준선 위치(칸 위에서, 칸 한 변 비율). Noto 한글 em 상자 위 끝 880/1000. */
        const val GHOST_BASELINE = 0.88
    }
}
