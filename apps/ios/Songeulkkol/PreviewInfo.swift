import CaptureKit
import Foundation

/// 미리보기·검수 화면이 읽는 만든 폰트의 요약. 글씨체를 열 때 다시 조합하지 않고 저장해 둔 값으로 바로 보여 주려고
/// 조합 보고서 전체가 아니라 화면에 쓰는 것만 담는다(`FontLibrary.preview`). Android `PreviewInfo`와 같다.
struct PreviewInfo {
    let data: Data
    let revision: UInt64
    /// 만든 글자 수.
    let glyphs: Int
    /// 만든 글자를 코드 포인트 순으로 이은 문자열. 저장해 둔 요약에서 읽은 것은 nil이다(검수 화면은 방금 만든 결과로만 연다).
    let mapped: String?
    /// 쓴 획이 없어 AI 조각으로 채운 슬롯 수.
    let aiSlots: Int
    /// 쓰고도 만들지 못한 글자의 안내 줄(「음절 — 없는 슬롯 없음」).
    let unmapped: [String]
    /// 처음 AI로 만드는 데 걸린 시간(초).
    let seconds: Double

    func with(mapped: String) -> PreviewInfo {
        PreviewInfo(data: data, revision: revision, glyphs: glyphs, mapped: mapped, aiSlots: aiSlots, unmapped: unmapped, seconds: seconds)
    }

    func with(seconds: Double) -> PreviewInfo {
        PreviewInfo(data: data, revision: revision, glyphs: glyphs, mapped: mapped, aiSlots: aiSlots, unmapped: unmapped, seconds: seconds)
    }
}

extension GeneratedFont {
    var preview: PreviewInfo {
        PreviewInfo(
            data: data, revision: revision, glyphs: report.mapped.unicodeScalars.count, mapped: report.mapped,
            aiSlots: report.aiSlots.count,
            unmapped: report.writtenUnmapped.map { "\($0.syllable) — \($0.slots.joined(separator: ", ")) 없음" },
            seconds: ai?.totalSeconds ?? 0
        )
    }
}
