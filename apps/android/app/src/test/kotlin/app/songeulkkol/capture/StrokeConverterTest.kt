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

    /**
     * 칸 확대(칸 크기 ±)가 생성 결과 굵기를 바꾸지 않는다는 근거: 같은 글씨를 칸 변·브러시 폭을 함께 키워 쓰면 저장되는 칸 기준
     * 굵기(`nominalWidth`)와 칸 좌표 점이 배율과 무관하게 같다. 화면 좌표만 다르고 AI 입력·윤곽은 칸 좌표로 만든다.
     */
    @Test
    fun cellScaleDoesNotChangeStoredWidthOrCellPoints() {
        fun converted(scale: Double): uniffi.ink_contract.Stroke {
            val rect = CellRect(100.0, 200.0, 400.0 * scale, 400.0 * scale)
            val ctx = CaptureSession(SampleSpec.prototype).beginStroke(rect, 6.0 * scale)
            // 칸 안 같은 상대 위치(0.25, 0.25)→(0.75, 0.75)를 화면 좌표로 쓴다.
            val pts = points(
                (rect.left + 0.25 * rect.width) to (rect.top + 0.25 * rect.height),
                (rect.left + 0.75 * rect.width) to (rect.top + 0.75 * rect.height),
            )
            return StrokeConverter.convert(pts, ctx, "id", 0u)
        }
        val base = converted(1.0)
        for (scale in listOf(1.5, 2.0)) {
            val s = converted(scale)
            assertEquals(base.tool.nominalWidth, s.tool.nominalWidth, 1e-12)
            for (i in base.samples.indices) {
                val a = affineApply(base.canvasToCell, base.samples[i].x, base.samples[i].y)
                val b = affineApply(s.canvasToCell, s.samples[i].x, s.samples[i].y)
                assertEquals(a.x, b.x, 1e-9)
                assertEquals(a.y, b.y, 1e-9)
            }
        }
    }
}
