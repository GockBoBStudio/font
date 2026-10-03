package app.songeulkkol.capture

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import androidx.core.graphics.withMatrix
import androidx.ink.rendering.android.canvas.CanvasStrokeRenderer
import uniffi.ink_contract.Affine2D
import uniffi.ink_contract.Role
import uniffi.mobile_bridge.SavedStroke

/**
 * 저장된 획을 화면과 같은 Ink 렌더러로 음절 칸 [0,1]²과 그 둘레 여백의 비트맵(`FRAME_SIZE`², 흰 바탕 검정 잉크 회색조)에 그린다.
 * 획이 칸 밖으로 나가도 잘리지 않게 여백을 둔다. 해상도는 기기의 칸 크기와 무관하게 고정이라 기기마다 같은 입력이 된다.
 * 굵기는 획을 쓴 때의 브러시 크기(캔버스 px)다.
 * Ink 렌더러는 네이티브라 기기에서만 돌며, 좌표 변환은 [toPixels]로 분리해 JVM에서 시험한다.
 */
object InkBitmaps {
    /** Rust `dm_input::CELL_SIZE`·`MARGIN`·`FRAME_SIZE`와 같아야 한다. */
    const val CELL_SIZE = 256
    const val MARGIN = CELL_SIZE / 4
    const val FRAME_SIZE = CELL_SIZE + 2 * MARGIN

    /** 저장 당시 캔버스 좌표 → 프레임 픽셀. `canvasToCell`(캔버스 → 칸 [0,1]²)에 칸 크기를 곱하고 여백만큼 민다. */
    fun toPixels(canvasToCell: Affine2D): Affine2D = canvasToCell.run {
        Affine2D(
            a = a * CELL_SIZE, b = b * CELL_SIZE, c = c * CELL_SIZE, d = d * CELL_SIZE,
            tx = tx * CELL_SIZE + MARGIN, ty = ty * CELL_SIZE + MARGIN,
        )
    }

    /** 획을 쓸 때의 브러시 크기(캔버스 px). 저장된 굵기는 칸 폭에 대한 비(`nominalWidth`)이고 캔버스 → 칸 배율이 칸 폭의 역수다. */
    fun brushSize(stroke: uniffi.ink_contract.Stroke): Float = (stroke.tool.nominalWidth / stroke.canvasToCell.a).toFloat()

    /** 렌더러는 한 번만 만든다(생성 스레드 하나에서 차례로 부른다). */
    private val renderer by lazy { CanvasStrokeRenderer.create() }

    /** 썸네일 전용 렌더러. 저장 스레드에서만 쓰므로 생성용 렌더러와 스레드가 겹치지 않게 따로 둔다. */
    private val thumbRenderer by lazy { CanvasStrokeRenderer.create() }

    /** `roles`에 든 역할의 획만 그려 회색조 바이트(행 우선, 0 검정)로 돌려준다. 그릴 획이 없으면 모두 흰색이다. */
    fun render(saved: List<SavedStroke>, roles: Set<Role>): ByteArray {
        val size = FRAME_SIZE
        val bitmap = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888)
        try {
            val canvas = Canvas(bitmap).apply { drawColor(Color.WHITE) }
            draw(canvas, renderer, saved.filter { it.stroke.role in roles }, ::toPixels) { Color.BLACK }
            val pixels = IntArray(size * size)
            bitmap.getPixels(pixels, 0, size, 0, 0, size, size)
            return ByteArray(size * size) { Color.red(pixels[it]).toByte() }
        } finally {
            bitmap.recycle()
        }
    }

    /**
     * 원고지 줄용 썸네일: 칸 [0,1]²만 `sizePx`² 투명 비트맵에 그린다(칸 밖으로 나간 획은 잘린다).
     * 저장 획이 칸 기준이라 칸 크기·배율·회전과 무관하다. 색은 획의 역할로 정한다.
     */
    fun thumbnail(saved: List<SavedStroke>, sizePx: Int, colorOf: (Role) -> Int): Bitmap {
        val bitmap = Bitmap.createBitmap(sizePx, sizePx, Bitmap.Config.ARGB_8888)
        draw(Canvas(bitmap), thumbRenderer, saved, { thumbnailPixels(it, sizePx) }, colorOf)
        return bitmap
    }

    /** 저장 당시 캔버스 좌표 → 썸네일 픽셀(칸 한 변이 `sizePx`). */
    fun thumbnailPixels(canvasToCell: Affine2D, sizePx: Int): Affine2D = canvasToCell.run {
        Affine2D(a = a * sizePx, b = b * sizePx, c = c * sizePx, d = d * sizePx, tx = tx * sizePx, ty = ty * sizePx)
    }

    private fun draw(
        canvas: Canvas,
        renderer: CanvasStrokeRenderer,
        saved: List<SavedStroke>,
        pixelsOf: (Affine2D) -> Affine2D,
        colorOf: (Role) -> Int,
    ) {
        for (s in saved) {
            val ink = InkStrokes.stroke(s, InkStrokes.brush(colorOf(s.stroke.role), brushSize(s.stroke))) ?: continue
            val m = InkStrokes.matrix(pixelsOf(s.stroke.canvasToCell))
            canvas.withMatrix(m) { renderer.draw(this, ink, m) }
        }
    }
}
