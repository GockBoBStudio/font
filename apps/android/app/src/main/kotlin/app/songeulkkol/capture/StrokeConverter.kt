package app.songeulkkol.capture

import uniffi.ink_contract.Affine2D
import uniffi.ink_contract.CoordSpace
import uniffi.ink_contract.InkSample
import uniffi.ink_contract.InputSource
import uniffi.ink_contract.Stroke
import uniffi.ink_contract.TimeBase
import uniffi.ink_contract.ToolInfo
import uniffi.mobile_bridge.schemaVersion

/**
 * Ink 확정 입력 한 점. Ink 객체는 네이티브 코드라 JVM 테스트에서 만들 수 없으므로 변환 핵심은 이 값으로 받는다
 * (Ink → 이 값은 `InkStrokes.points`). 미지원 속성은 `null`.
 */
data class InputPoint(
    val x: Float,
    val y: Float,
    /** 획 시작 기준 경과 시간. */
    val elapsedMs: Long,
    /** 0..1 */
    val pressure: Float?,
    /** 화면 수직 기준(0 = 수직). */
    val tiltRad: Float?,
    val orientationRad: Float?,
)

/**
 * Ink 확정 획 → 공통 `Stroke` 변환.
 *
 * - 샘플은 Ink가 `finishStroke`로 넘긴 확정 입력(`Stroke.inputs`)이다. 예측 입력은 확정 획에 들어가지 않는다.
 * - 취소된 획(`cancelStroke`)은 확정되지 않으므로 이 변환을 거치지 않는다.
 * - 좌표는 `InProgressStrokesView`의 px이다(`CoordSpace.CANVAS`).
 */
object StrokeConverter {
    const val BRUSH_ID = "ink-marker"
    val BRUSH_VERSION: UInt = 1u

    /** `source`는 Ink 확정 입력이 아닌 예비 점(`ANDROID_MOTION_EVENT`)일 때만 바꾼다. */
    fun convert(
        points: List<InputPoint>,
        context: StrokeContext,
        strokeId: String,
        order: UInt,
        source: InputSource = InputSource.ANDROID_INK,
    ): Stroke = Stroke(
        schemaVersion = schemaVersion(),
        strokeId = strokeId,
        sampleId = context.sampleId,
        role = context.role,
        syllable = context.syllable,
        layout = context.layout,
        order = order,
        coordSpace = CoordSpace.CANVAS,
        canvasToCell = canvasToCell(context.cellRect),
        timeBase = TimeBase.STROKE_RELATIVE_MS,
        samples = points.map { p ->
            InkSample(
                x = p.x.toDouble(),
                y = p.y.toDouble(),
                tMs = p.elapsedMs.toDouble(),
                pressure = p.pressure?.coerceIn(0f, 1f),
                tiltRad = p.tiltRad,
                azimuthRad = p.orientationRad,
            )
        },
        tool = ToolInfo(
            brushId = BRUSH_ID,
            brushVersion = BRUSH_VERSION,
            nominalWidth = context.toolWidth / context.cellRect.width,
        ),
        inputSource = source,
    )

    /** 음절 칸 → [0,1]² 변환. */
    fun canvasToCell(rect: CellRect): Affine2D = Affine2D(
        a = 1 / rect.width, b = 0.0, c = 0.0, d = 1 / rect.height,
        tx = -rect.left / rect.width, ty = -rect.top / rect.height,
    )
}
