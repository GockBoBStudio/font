package app.songeulkkol.capture

import org.junit.Assert.assertEquals
import org.junit.Test
import uniffi.mobile_bridge.affineApply

class InkBitmapsTest {
    private val cell = CellRect(100.0, 50.0, 400.0, 400.0)
    private val context = CaptureSession(SampleSpec.prototype).beginStroke(cell, 6.0)
    private val stroke = StrokeConverter.convert(
        listOf(InputPoint(100f, 50f, 0L, null, null, null), InputPoint(500f, 450f, 8L, null, null, null)),
        context, "id", 0u,
    )

    @Test
    fun cellCornersLandInsideTheMargin() {
        val m = InkBitmaps.toPixels(stroke.canvasToCell)
        val first = affineApply(m, stroke.samples[0].x, stroke.samples[0].y)
        val last = affineApply(m, stroke.samples[1].x, stroke.samples[1].y)
        assertEquals(listOf(64.0, 64.0, 320.0, 320.0), listOf(first.x, first.y, last.x, last.y).map { Math.round(it * 1e6) / 1e6 })
    }

    @Test
    fun brushSizeIsTheCanvasPixelsTheStrokeWasWrittenWith() {
        assertEquals(6.0, InkBitmaps.brushSize(stroke).toDouble(), 1e-4)
    }

    @Test
    fun thumbnailMapsTheCellCornersToTheBitmapCorners() {
        val m = InkBitmaps.thumbnailPixels(stroke.canvasToCell, 128)
        val first = affineApply(m, stroke.samples[0].x, stroke.samples[0].y)
        val last = affineApply(m, stroke.samples[1].x, stroke.samples[1].y)
        assertEquals(listOf(0.0, 0.0, 128.0, 128.0), listOf(first.x, first.y, last.x, last.y).map { Math.round(it * 1e6) / 1e6 })
    }
}
