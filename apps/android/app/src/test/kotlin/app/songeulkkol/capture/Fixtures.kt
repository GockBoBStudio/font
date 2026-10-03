package app.songeulkkol.capture

import uniffi.ink_contract.Stroke

val cell = CellRect(100.0, 200.0, 400.0, 400.0)

fun points(vararg xy: Pair<Number, Number>, pressure: Float? = 0.5f) = xy.mapIndexed { i, (x, y) ->
    InputPoint(x.toFloat(), y.toFloat(), elapsedMs = i * 8L, pressure = pressure, tiltRad = 0.3f, orientationRad = 0.5f)
}

/** 펜 다운 → 확정까지 한 획. `convert`는 확정 콜백에서 하는 변환과 같다. */
fun CaptureSession.commitStroke(vararg xy: Pair<Number, Number>): Committed {
    val context = beginStroke(cell, 6.0)
    endStroke()
    return commit(context) { id, order -> StrokeConverter.convert(points(*xy), context, id, order) }
}

/** 한 획을 쓰고 저장할 획만 돌려준다. */
fun CaptureSession.write(vararg xy: Pair<Number, Number>): Stroke = commitStroke(*xy).commit.stroke

/** 칸 [0,1]² 좌표를 [cell] 기준 캔버스 좌표로. */
fun at(x: Double, y: Double) = cell.left + x * cell.width to cell.top + y * cell.height

/** '가'를 필순대로: ㄱ, ㅏ 세로획, ㅏ 곁획. */
val ga = listOf(
    arrayOf(at(0.1, 0.2), at(0.45, 0.2), at(0.4, 0.8)),
    arrayOf(at(0.75, 0.05), at(0.75, 0.95)),
    arrayOf(at(0.75, 0.5), at(0.9, 0.5)),
)

/**
 * '값'(초성 구역 x < 0.62, y < 0.578)을 받침 전까지: ㄱ, 초·중성 경계 바로 왼쪽의 세로획, ㅏ 세로획, ㅏ 곁획.
 * 둘째 획은 초성 구역 안이지만 초성 획수(ㄱ 1획)를 넘으므로 처음엔 중성이다. ㅏ 두 획이 오면 ㅏ가 2획이라 초성으로 바뀐다.
 */
val gan = listOf(
    arrayOf(at(0.1, 0.1), at(0.45, 0.1), at(0.4, 0.5)),
    arrayOf(at(0.6, 0.1), at(0.6, 0.5)),
    arrayOf(at(0.75, 0.05), at(0.75, 0.55)),
    arrayOf(at(0.75, 0.3), at(0.9, 0.3)),
)
