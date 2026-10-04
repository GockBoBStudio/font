import Foundation

/// 앱이 어느 단계에서 종료돼도 하던 것을 이어 하려고 저장소에 적어 두는 단계(`StoreHandle.setProgress`). Android `Stage`와 같다.
public enum Stage: String {
    /// 36자를 쓰는 중이거나 아직 만들지 않았다. 저장할 것이 없다.
    case writing
    /// AI가 만드는 중. 앱이 종료되면 생성은 모델부터 다시 돈다.
    case generating
    /// 검수 화면. 고른 조각을 함께 저장한다.
    case review
    /// 검수에서 고른 조각의 출처 글자를 다시 쓰는 중.
    case fixing
    /// 다 쓰고 조합을 다시 하는 중. 조합은 다시 해도 같은 결과라 이어 하면 된다.
    case finishing
    /// 폰트를 만들었고 미리보기·내보내기 단계다.
    case done
}

/// 다시 쓰기 세션: 글자 목록과 글자마다의 표본 ID(이미 쓴 획을 이어받으려고 같은 ID로 복원한다).
public struct FixPlan: Equatable {
    public var characters: String
    public var sampleIds: [String]
    public var groupLabel: String

    public init(characters: String, sampleIds: [String], groupLabel: String) {
        self.characters = characters
        self.sampleIds = sampleIds
        self.groupLabel = groupLabel
    }
}

/// 저장하는 진행 상태. Android와 같은 한 줄 형식이다: `v1`, 단계, 광고 보상 여부(0/1), 고른 조각 번호(쉼표),
/// 다시 쓰기 라벨, 글자, 표본 ID(쉼표)를 탭으로 잇는다. 알아볼 수 없으면 아무것도 하지 않던 상태로 본다.
public struct Progress: Equatable {
    public var stage: Stage
    /// 보상형 광고를 끝까지 봤다. 이어서 만들 때 광고 없이 바로 생성한다.
    public var adEarned: Bool
    /// 검수에서 고른 조각의 슬롯 번호(`slotIdsOf`).
    public var selected: [Int]
    public var fix: FixPlan?
    /// 고른 조각을 저장한 적이 있다. 모두 해제한 빈 선택도 저장한 것이라, 이어 열 때 처음 상태(만들지 못한 글자 표시)로 되돌리지 않는다.
    public var touched: Bool

    public init(stage: Stage = .writing, adEarned: Bool = false, selected: [Int] = [], fix: FixPlan? = nil, touched: Bool? = nil) {
        self.stage = stage
        self.adEarned = adEarned
        self.selected = selected
        self.fix = fix
        self.touched = touched ?? !selected.isEmpty
    }

    public func encode() -> String {
        ["v1", stage.rawValue, adEarned ? "1" : "0", selected.isEmpty ? (touched ? "-" : "") : selected.map(String.init).joined(separator: ","),
         fix?.groupLabel ?? "", fix?.characters ?? "", fix?.sampleIds.joined(separator: ",") ?? ""].joined(separator: "\t")
    }

    public static func decode(_ text: String?) -> Progress {
        guard let text else { return Progress() }
        let f = text.split(separator: "\t", omittingEmptySubsequences: false).map(String.init)
        guard f.count == 7, f[0] == "v1" else { return Progress() }
        let ids = f[6].split(separator: ",").map(String.init)
        // 글자 수와 표본 ID 수가 다르면 다시 쓰기 목록은 버린다.
        let fix = !f[5].isEmpty && ids.count == f[5].count ? FixPlan(characters: f[5], sampleIds: ids, groupLabel: f[4]) : nil
        return Progress(stage: Stage(rawValue: f[1]) ?? .writing, adEarned: f[2] == "1",
                        selected: f[3].split(separator: ",").compactMap { Int($0) }, fix: fix, touched: !f[3].isEmpty)
    }
}
