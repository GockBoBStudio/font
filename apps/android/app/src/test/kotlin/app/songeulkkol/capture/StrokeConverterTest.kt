package app.songeulkkol.capture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import uniffi.ink_contract.CoordSpace
import uniffi.ink_contract.InputSource
import uniffi.mobile_bridge.affineApply
import uniffi.mobile_bridge.schemaVersion

class StrokeConverterTest {
    private val context = CaptureSession(SampleSpec.prototype).beginStroke(cell, 6.0)

    @Test
    fun convertsCanvasPointsWithCellMapping() {
        val s = StrokeConverter.convert(points(100 to 200, 300 to 400, 500 to 600), context, "id", 3u)
        assertEquals(3, s.samples.size)
        assertEquals(100.0, s.samples[0].x, 0.0)
        assertEquals(16.0, s.samples[2].tMs, 0.0)
        assertEquals(CoordSpace.CANVAS, s.coordSpace)
        assertEquals(InputSource.ANDROID_INK, s.inputSource)
        assertEquals(3u, s.order)
        assertEquals(schemaVersion(), s.schemaVersion)
        assertEquals(6.0 / 400.0, s.tool.nominalWidth, 1e-12)
        // 칸의 두 모서리가 Rust 변환으로 [0,1]²의 모서리가 된다.
        val first = affineApply(s.canvasToCell, s.samples[0].x, s.samples[0].y)
        val last = affineApply(s.canvasToCell, s.samples[2].x, s.samples[2].y)
        assertEquals(listOf(0.0, 0.0, 1.0, 1.0), listOf(first.x, first.y, last.x, last.y).map { Math.round(it * 1e9) / 1e9 })
    }

    @Test
    fun pressureIsClampedAndAnglesKept() {
        val p = StrokeConverter.convert(points(1 to 1, pressure = 1.7f), context, "id", 0u).samples[0]
        assertEquals(1f, p.pressure)
        assertEquals(0.3f, p.tiltRad)
        assertEquals(0.5f, p.azimuthRad)
    }

    @Test
    fun missingPressureStaysMissing() {
        val s = StrokeConverter.convert(points(1 to 1, 2 to 2, pressure = null), context, "id", 0u)
        assertTrue("필압 미지원을 0으로 위조하지 않음", s.samples.all { it.pressure == null })
    }
}
