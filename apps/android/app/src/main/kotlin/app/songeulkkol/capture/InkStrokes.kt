package app.songeulkkol.capture

import android.graphics.Matrix
import androidx.ink.brush.Brush
import androidx.ink.brush.InputToolType
import androidx.ink.brush.StockBrushes
import androidx.ink.storage.decode
import androidx.ink.storage.encode
import androidx.ink.strokes.MutableStrokeInputBatch
import androidx.ink.strokes.Stroke
import androidx.ink.strokes.StrokeInput
import androidx.ink.strokes.StrokeInputBatch
import java.io.ByteArrayOutputStream
import uniffi.ink_contract.Affine2D
import uniffi.ink_contract.InputSource
import uniffi.mobile_bridge.SavedStroke

/** Ink 객체와 공통 획 사이의 변환. Ink는 네이티브 코드라 이 파일은 기기에서만 동작한다. */
object InkStrokes {
    /** 재현 가능한 한 종류의 브러시(TODO: MVP 브러시 1종). 폭은 캔버스 px.
     * 화면에 보인 굵기가 AI 입력과 폰트 윤곽이 되므로(`InkBitmaps`) 필압에 반응하는 pressurePen이어야 필압이 폰트에 들어간다. */
    fun brush(colorArgb: Int, size: Float): Brush =
        Brush.createWithColorIntArgb(StockBrushes.pressurePen(), colorArgb, size, 0.1f)

    /** 확정 입력 → 변환용 점 목록. 필압·기울기·방향은 배치가 제공할 때만 넣는다. */
    fun points(batch: StrokeInputBatch): List<InputPoint> {
        val input = StrokeInput()
        val hasPressure = batch.hasPressure()
        val hasTilt = batch.hasTilt()
        val hasOrientation = batch.hasOrientation()
        return List(batch.size) { i ->
            batch.populate(i, input)
            InputPoint(
                x = input.x,
                y = input.y,
                elapsedMs = input.elapsedTimeMillis,
                pressure = input.pressure.takeIf { hasPressure },
                tiltRad = input.tiltRadians.takeIf { hasTilt },
                orientationRad = input.orientationRadians.takeIf { hasOrientation },
            )
        }
    }

    /** 복구용 Ink 고유 원본. 획 하나의 입력 배치를 `ink-storage` 형식으로 담는다. */
    fun nativeOriginal(batch: StrokeInputBatch): ByteArray =
        ByteArrayOutputStream().also { batch.encode(it) }.toByteArray()

    /** 다시 그릴 획과, 저장 당시 캔버스 → 현재 캔버스 변환. */
    class Restored(val strokeId: String, val stroke: Stroke, val transform: Matrix)

    /**
     * 저장된 획을 현재 음절 칸에 맞춰 다시 그릴 Ink 획으로 만든다. Ink 원본을 우선 쓰고,
     * 없거나 읽지 못하면 공통 획에서 재구성한다. 어느 쪽이든 저장 당시 칸 → 현재 칸으로 옮긴다.
     */
    fun restore(saved: SavedStroke, cellRect: CellRect, brush: Brush): Restored? {
        val s = saved.stroke
        val transform = matrix(s.canvasToCell).apply { postConcat(inverse(matrix(StrokeConverter.canvasToCell(cellRect)))) }
        return Restored(s.strokeId, stroke(saved, brush) ?: return null, transform)
    }

    /** 저장된 획 → Ink 획(저장 당시 캔버스 좌표 그대로). Ink 원본이 없거나 읽지 못하면 공통 획에서 재구성한다. */
    fun stroke(saved: SavedStroke, brush: Brush): Stroke? {
        val batch = nativeOriginal(saved)?.let { runCatching { StrokeInputBatch.decode(it.inputStream()) }.getOrNull() }
            ?: fromCommon(saved.stroke) ?: return null
        return Stroke(brush, batch)
    }

    /** Ink가 만든 원본만 디코더에 넘긴다. 다른 플랫폼 원본은 형식이 달라 네이티브 디코더에 넣지 않는다. */
    fun nativeOriginal(saved: SavedStroke): ByteArray? = saved.nativeOriginal.takeIf { saved.stroke.inputSource == InputSource.ANDROID_INK }

    /** 공통 획 → Ink 입력 배치(좌표는 저장 당시 캔버스 그대로). `points`의 역변환. */
    private fun fromCommon(s: uniffi.ink_contract.Stroke): StrokeInputBatch? {
        if (s.samples.isEmpty()) return null
        val batch = MutableStrokeInputBatch()
        for (p in s.samples) {
            batch.add(
                InputToolType.STYLUS,
                p.x.toFloat(),
                p.y.toFloat(),
                p.tMs.toLong(),
                StrokeInput.NO_STROKE_UNIT_LENGTH,
                p.pressure ?: StrokeInput.NO_PRESSURE,
                p.tiltRad ?: StrokeInput.NO_TILT,
                p.azimuthRad ?: StrokeInput.NO_ORIENTATION,
            )
        }
        return batch
    }

    fun matrix(m: Affine2D) = Matrix().apply {
        setValues(floatArrayOf(m.a.toFloat(), m.c.toFloat(), m.tx.toFloat(), m.b.toFloat(), m.d.toFloat(), m.ty.toFloat(), 0f, 0f, 1f))
    }

    private fun inverse(m: Matrix) = Matrix().also { m.invert(it) }
}
