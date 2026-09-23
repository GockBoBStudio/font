package app.songeulkkol.capture

import uniffi.ink_contract.Stroke

val cell = CellRect(100.0, 200.0, 400.0, 400.0)

fun points(vararg xy: Pair<Number, Number>, pressure: Float? = 0.5f) = xy.mapIndexed { i, (x, y) ->
    InputPoint(x.toFloat(), y.toFloat(), elapsedMs = i * 8L, pressure = pressure, tiltRad = 0.3f, orientationRad = 0.5f)
}

/** 펜 다운 → 확정까지 한 획. `convert`는 확정 콜백에서 하는 변환과 같다. */
fun CaptureSession.write(vararg xy: Pair<Number, Number>): Stroke {
    val context = beginStroke(cell, 6.0)
    endStroke()
    return commit(context) { id, order -> StrokeConverter.convert(points(*xy), context, id, order) }.stroke
}
