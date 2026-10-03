package app.songeulkkol

import app.songeulkkol.capture.GeneratedFont

/**
 * 미리보기·검수 화면이 읽는 만든 폰트의 요약. 글씨체를 열 때 다시 조합하지 않고 저장해 둔 값으로 바로 보여 주려고
 * 조합 보고서 전체가 아니라 화면에 쓰는 것만 담는다([FontLibrary.preview]).
 */
data class PreviewInfo(
    val data: ByteArray,
    val revision: ULong,
    /** 만든 글자 수. */
    val glyphs: Int,
    /** 만든 글자를 코드 포인트 순으로 이은 문자열. 저장해 둔 요약에서 읽은 것은 null이다(검수 화면은 방금 만든 결과로만 연다). */
    val mapped: String?,
    /** 쓴 획이 없어 AI 조각으로 채운 슬롯 수. */
    val aiSlots: Int,
    /** 쓰고도 만들지 못한 글자의 안내 줄(「음절 — 없는 슬롯 없음」). */
    val unmapped: List<String>,
    /** 처음 AI로 만드는 데 걸린 시간(초). */
    val seconds: Double,
)

fun GeneratedFont.toPreview(): PreviewInfo {
    val mapped = report?.mapped ?: ai?.mapped
    return PreviewInfo(
        data = data,
        revision = revision,
        glyphs = mapped?.let { it.codePointCount(0, it.length) } ?: 0,
        mapped = mapped,
        aiSlots = report?.aiSlots?.size ?: 0,
        unmapped = report?.writtenUnmapped?.map { "${it.syllable} — ${it.slots.joinToString(", ")} 없음" }.orEmpty(),
        seconds = ai?.seconds ?: 0.0,
    )
}
