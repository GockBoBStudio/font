import CoreGraphics
import Foundation

/// 작성할 표본 하나. 역할 목록과 배치는 Rust 분해 결과로 정한다.
public struct SampleSpec: Equatable {
    public let syllable: UInt32
    public let character: String
    public let sampleId: String
    public let layout: SyllableLayout
    /// 입력 순서. 받침이 없으면 L·V만.
    public let roles: [Role]
    /// 역할별 표시용 자모.
    public let jamo: [Role: String]
    /// 진행 표시용 표본 그룹 이름. 예: `A`, `E·보완`. 그룹 없이 만든 표본은 `nil`.
    public let groupLabel: String?

    public init?(character: Character, groupLabel: String? = nil) {
        guard let scalar = character.unicodeScalars.first,
              character.unicodeScalars.count == 1,
              let d = decompose(codepoint: scalar.value) else { return nil }
        syllable = scalar.value
        self.character = String(character)
        // 코드포인트 기반이라 재실행해도 같다. 문서의 행 순서를 영구 ID로 쓰지 않는다.
        sampleId = String(format: "sample-%04X", scalar.value)
        layout = d.layout
        var jamo: [Role: String] = [.l: d.lChar, .v: d.vChar]
        jamo[.t] = d.tChar
        self.jamo = jamo
        roles = jamo[.t] == nil ? [.l, .v] : [.l, .v, .t]
        self.groupLabel = groupLabel
    }

    /// 작성 표본 목록. Rust `sample_groups`(A–D 기본, E–G 받침 보완)의 순서 그대로다. Android와 같다.
    public static let standard: [SampleSpec] = sampleGroups().flatMap(specs)

    /// 손글씨 실험 목록: 표준 목록 뒤에 Rust `experiment_group`(X·실험). DEBUG 빌드의 실험 프로젝트만 쓴다. Android와 같다.
    public static let experiment: [SampleSpec] = standard + specs(experimentGroup())

    private static func specs(_ g: SampleGroupInfo) -> [SampleSpec] {
        g.syllables.map { SampleSpec(character: Character(Unicode.Scalar($0)!), groupLabel: g.label)! }
    }

    /// TODO 1단계 프로토타입: 배치 6종 + 겹받침. 테스트·기준 fixture용.
    public static let prototype: [SampleSpec] = "가고과각국곽값".compactMap { SampleSpec(character: $0) }
}

public enum CaptureSessionError: Error, Equatable {
    /// 획을 쓰는 중에는 표본을 바꾸거나 획을 지우지 않는다.
    case strokeInProgress
    /// 역할에 획이 없다. 사용자 확인 후 `force: true`로 다시 호출한다.
    case roleEmpty(Role)
    case noMoreSamples
}

/// 획을 확정하며 만든 명령. 새 획 저장과, 다시 나눈 결과 역할이 바뀐 앞 획들의 재배정(없으면 `nil`).
public struct Committed: Equatable {
    public let stroke: Stroke
    public let reassign: Command?

    /// 함께 저장할 명령 묶음(`SaveQueue.enqueue`).
    public var commands: [Command] { [.commitStroke(stroke: stroke)] + (reassign.map { [$0] } ?? []) }
}

/// 음절을 마칠 때 사용자에게 확인을 요청한다. `reassign`은 모든 역할을 채우려 다시 나눠 바뀐 역할(없으면 `nil`).
public struct Review: Equatable {
    public let reassign: Command?
}

/// 표본 전환, 한 번에 쓴 획의 역할 나누기, 공통 명령 생성을 담당하는 UI 없는 상태 기계. 메인 스레드에서만 쓴다.
///
/// 역할은 버튼으로 정하지 않는다. 획을 확정할 때마다 그 표본의 획 전체를 순서대로 다시 나눈다(Rust `font_core::segment`,
/// JAMO_PIPELINE 4절). 경계 막대로 고친 획과 저장소에서 복원한 획은 고정해 두고, 그 뒤에 쓴 획만 나눈다.
/// 역할이 바뀐 획은 곧바로 `AssignRoles`로 저장하므로 저장소가 늘 화면과 같은 역할을 갖는다. Android `CaptureSession`과 같다.
public final class CaptureSession {
    /// 확정 순서대로의 획. 비용은 이 화면에서 쓴 획만 있다(복원한 획은 고정이라 다시 나누지 않는다).
    private final class Written {
        let id: String
        var role: Role
        let costs: RoleCosts?
        init(id: String, role: Role, costs: RoleCosts?) {
            self.id = id
            self.role = role
            self.costs = costs
        }
    }

    private final class SampleStrokes {
        var strokes: [Written] = []
        /// 앞에서부터 역할을 고정한 획 수.
        var pinned = 0
        /// 음절을 마칠 때 나눈 결과의 2위 후보와의 비용 차이. 쓰는 중이거나 고정한 뒤에는 무한대.
        var margin = Double.infinity
        /// 마칠 때 확인을 요청했다. 획이 바뀌면 다시 요청한다.
        var reviewed = false
    }

    /// 실기기 19자(`segment_eval`, 마칠 때 기준)에서 틀린 음절의 여백은 0.008, 맞힌 음절은 0.013부터였다.
    private static let uncertainMargin = 0.02
    private static let zeroCosts = RoleCosts(l: 0, v: 0, t: 0)

    public let samples: [SampleSpec]
    public private(set) var sampleIndex = 0
    /// 펜 다운 때 고정한 문맥. 도구 사용이 끝나면 비운다.
    private var pendingContext: StrokeContext?
    public var isStrokeActive: Bool { pendingContext != nil }
    private var nextOrder: [String: UInt32] = [:]
    private var written: [String: SampleStrokes] = [:]

    public init(samples: [SampleSpec]) {
        precondition(!samples.isEmpty)
        self.samples = samples
    }

    /// 저장소의 이어 쓰기 상태로 순서 번호와 표본별 획을 복원하고, 첫 미완료 표본으로 이동한다.
    /// 순서 번호는 저장소가 실행 취소된 획까지 포함해 계산하므로 다시 쓰이지 않는다. 복원한 획의 역할은 모두 고정한다.
    public func restore(from state: ResumeState) {
        nextOrder = Dictionary(uniqueKeysWithValues: state.nextOrder.map { ($0.sampleId, $0.next) })
        written = [:]
        for s in state.active.sorted(by: { $0.order < $1.order }) {
            let sample = written[s.sampleId] ?? SampleStrokes()
            written[s.sampleId] = sample
            sample.strokes.append(Written(id: s.strokeId, role: s.role, costs: nil))
        }
        for w in written.values { w.pinned = w.strokes.count }
        pendingContext = nil
        let firstIncomplete = samples.firstIndex { sample in
            let roles = written[sample.sampleId]?.strokes.map(\.role) ?? []
            return sample.roles.contains { !roles.contains($0) }
        }
        sampleIndex = firstIncomplete ?? samples.count - 1
    }

    public var currentSample: SampleSpec { samples[sampleIndex] }
    private var current: SampleStrokes? { written[currentSample.sampleId] }

    /// 현재 표본의 획 역할(확정 순서). 경계 막대와 획 색칠에 쓴다.
    public var currentRoles: [Role] { current?.strokes.map(\.role) ?? [] }

    /// 현재 표본의 획 ID(확정 순서).
    public var currentStrokeIds: [String] { current?.strokes.map(\.id) ?? [] }

    /// 현재 표본의 역할을 경계 막대로 나타낼 수 있는지(`fitsBar`). 아니면(단계 입력으로 복원) 막대로 고칠 수 없다.
    public var rolesFitBar: Bool { fitsBar(currentRoles, hasFinal: currentSample.layout.hasFinal) }

    /// 음절을 마칠 때 나눈 결과가 2위 후보와 거의 비겨 경계 막대로 확인을 권하는지. 쓰는 중에는 후보가 많아 여백이
    /// 다르게 분포하므로 보지 않는다.
    public var needsCheck: Bool { (current?.margin ?? .infinity) < Self.uncertainMargin }

    /// 다음 펜 다운의 임시 역할(직전 획의 역할). 잉크 색에 쓴다.
    public var provisionalRole: Role { current?.strokes.last?.role ?? .l }

    // MARK: 획

    /// 펜 다운. 표본·음절 칸을 이 시점에 고정한다. 역할은 임시이며 확정할 때 다시 정한다.
    public func beginStroke(cellRect: CGRect, toolWidth: CGFloat) {
        pendingContext = makeContext(cellRect: cellRect, toolWidth: toolWidth)
    }

    /// 도구 사용 종료. 확정되지 않은(취소된) 획의 문맥은 버린다.
    public func endStroke() {
        pendingContext = nil
    }

    /// drawing에 새 획이 추가됐을 때 호출한다. 펜 다운 때 고정한 문맥이 없을 때만 칸 좌표를 계산한다.
    public func contextForCommittedStroke(cellRect: @autoclosure () -> CGRect, toolWidth: CGFloat) -> StrokeContext {
        pendingContext ?? makeContext(cellRect: cellRect(), toolWidth: toolWidth)
    }

    private func makeContext(cellRect: CGRect, toolWidth: CGFloat) -> StrokeContext {
        let s = currentSample
        return StrokeContext(
            sampleId: s.sampleId, role: provisionalRole, syllable: s.syllable,
            layout: s.layout, cellRect: cellRect, toolWidth: toolWidth
        )
    }

    /// 확정 획을 기록하고 저장할 명령을 만든다. 획 ID·순서는 앱이 부여한다(`PKStroke.strokeID`는 iOS 27 이상 전용).
    /// 표본의 획을 다시 나눠 새 획은 정한 역할로 저장하고, 역할이 바뀐 앞 획은 재배정 명령으로 돌려준다.
    public func commit(context: StrokeContext, convert: (_ strokeId: String, _ order: UInt32) -> Stroke) -> Committed {
        let order = nextOrder[context.sampleId, default: 0]
        nextOrder[context.sampleId] = order + 1
        var stroke = convert("\(context.sampleId)-\(UUID().uuidString.lowercased())", order)
        let sample = written[context.sampleId] ?? SampleStrokes()
        written[context.sampleId] = sample
        let added = Written(id: stroke.strokeId, role: stroke.role, costs: roleCosts(stroke: stroke))
        sample.strokes.append(added)
        sample.reviewed = false
        let changed = resegment(sample, syllable: context.syllable, complete: false)
        stroke.role = added.role
        return Committed(stroke: stroke, reassign: reassign(context.sampleId, changed.filter { $0 !== added }))
    }

    /// 고정하지 않은 획을 다시 나누고 역할이 바뀐 획을 돌려준다. 조건에 맞는 경계가 없으면 그대로 둔다.
    /// 구역 표에 없는 음절은 위치 비용 없이 획 순서와 획수로만 나눈다.
    private func resegment(_ sample: SampleStrokes, syllable: UInt32, complete: Bool) -> [Written] {
        // 고정한 획의 위치 비용은 결과에 영향이 없으므로 0으로 채운다(고정 역할과 획수만 따진다).
        let costs = sample.strokes.enumerated().map { i, w in i >= sample.pinned ? w.costs ?? Self.zeroCosts : Self.zeroCosts }
        // 단계 입력으로 복원한 획은 역할 순서가 섞여 있을 수 있다. 역할별 획수만 같으면 되므로 정렬해 넘기고,
        // 고정한 획의 실제 역할은 결과로 덮지 않는다.
        let pinned = sample.strokes.prefix(sample.pinned).map(\.role).sorted { $0.rank < $1.rank }
        let result = segmentStrokes(costs: costs, syllable: syllable, pinned: pinned, complete: complete)
        sample.margin = complete ? result?.margin ?? .infinity : .infinity
        guard let result else { return [] }
        return zip(sample.strokes, result.roles).dropFirst(sample.pinned).compactMap { w, role in
            guard w.role != role else { return nil }
            w.role = role
            return w
        }
    }

    private func reassign(_ sampleId: String, _ changed: [Written]) -> Command? {
        changed.isEmpty ? nil : .assignRoles(sampleId: sampleId, assignments: changed.map { RoleAssignment(strokeId: $0.id, role: $0.role) })
    }

    /// 경계 막대 보정. 앞 `first`획은 초성, `second`획까지는 중성, 나머지는 종성이다(받침 없는 음절은 `second` = 획 수).
    /// 모든 획의 역할을 고정하므로 이후에 쓰는 획만 자동으로 나눈다. 바뀐 획이 없으면 `nil`.
    public func setBoundaries(first: Int, second: Int) throws -> Command? {
        guard !isStrokeActive else { throw CaptureSessionError.strokeInProgress }
        guard let sample = current else { return nil }
        let n = sample.strokes.count
        precondition(validBoundaries(first: first, second: second, count: n, hasFinal: currentSample.layout.hasFinal))
        let changed = sample.strokes.enumerated().compactMap { i, w -> Written? in
            let role = roleAt(i, first: first, second: second)
            guard w.role != role else { return nil }
            w.role = role
            return w
        }
        sample.pinned = n
        sample.margin = .infinity
        return reassign(currentSample.sampleId, changed)
    }

    /// 표본의 마지막 획을 되돌리고 남은 획을 다시 나눈다. 되돌릴 획이 없으면 빈 목록.
    public func undoLast() throws -> [Command] {
        guard !isStrokeActive else { throw CaptureSessionError.strokeInProgress }
        guard let sample = current, let last = sample.strokes.popLast() else { return [] }
        sample.pinned = min(sample.pinned, sample.strokes.count)
        sample.reviewed = false
        let changed = resegment(sample, syllable: currentSample.syllable, complete: false)
        return [.undoStroke(strokeId: last.id)] + (reassign(currentSample.sampleId, changed).map { [$0] } ?? [])
    }

    /// 현재 표본의 획을 모두 비운다. 반환한 ID의 획을 캔버스에서도 지운다.
    public func rewriteSample() throws -> (commands: [Command], removed: [String]) {
        guard !isStrokeActive else { throw CaptureSessionError.strokeInProgress }
        let removed = written.removeValue(forKey: currentSample.sampleId)?.strokes.map(\.id) ?? []
        if removed.isEmpty { return ([], removed) }
        return (currentSample.roles.map { .rewriteRole(sampleId: currentSample.sampleId, role: $0) }, removed)
    }

    // MARK: 전환

    /// 음절을 마칠 때 모든 역할에 획이 있게 다시 나눈다. 역할이 바뀌었거나 결과가 애매하면(`needsCheck`) 확인을 요청하며,
    /// 호출자는 색을 보여 주고 다음 글자로 넘어가지 않는다. 같은 획으로 다시 부르면 요청하지 않는다.
    /// `nil`이면 넘어가도 된다. 획이 모자라 나눌 수 없으면 `nextSample`이 빈 역할 확인을 요구한다.
    public func completeSample() throws -> Review? {
        guard !isStrokeActive else { throw CaptureSessionError.strokeInProgress }
        guard let sample = current, !sample.reviewed else { return nil }
        let changed = resegment(sample, syllable: currentSample.syllable, complete: true)
        if changed.isEmpty, !needsCheck { return nil }
        sample.reviewed = true
        return Review(reassign: reassign(currentSample.sampleId, changed))
    }

    /// 다음 표본. 비어 있는 역할이 있으면 확인을 요구한다.
    public func nextSample(force: Bool = false) throws {
        guard !isStrokeActive else { throw CaptureSessionError.strokeInProgress }
        guard sampleIndex + 1 < samples.count else { throw CaptureSessionError.noMoreSamples }
        if !force, let empty = currentSample.roles.first(where: { !currentRoles.contains($0) }) {
            throw CaptureSessionError.roleEmpty(empty)
        }
        sampleIndex += 1
    }

    /// 이전 표본. 잘못 넘긴 글자로 돌아가 되돌리기·다시 쓰기를 할 수 있다. 빈 역할 확인은 하지 않는다.
    public func previousSample() throws {
        guard !isStrokeActive else { throw CaptureSessionError.strokeInProgress }
        guard sampleIndex > 0 else { throw CaptureSessionError.noMoreSamples }
        sampleIndex -= 1
    }
}

extension Role {
    /// 쓰는 순서(초성 → 중성 → 종성).
    var rank: Int {
        switch self {
        case .l: 0
        case .v: 1
        case .t: 2
        }
    }
}

/// 경계 막대가 놓일 수 있는 자리. 초성은 비지 않고 손잡이는 서로 넘지 않는다. 쓰는 중이라 뒤 역할이 비는 것만 허용하므로
/// 두 손잡이는 끝(`count`)에서만 겹친다. 받침 없는 음절은 두 번째 손잡이가 늘 끝이다.
public func validBoundaries(first: Int, second: Int, count n: Int, hasFinal: Bool) -> Bool {
    first >= 1 && first <= second && second <= n && (first < second || second == n) && (hasFinal || second == n)
}

/// 역할이 획 순서대로 초·중·종성으로 이어지는지(`[초성][중성][종성]`).
public func inOrder(_ roles: [Role]) -> Bool {
    zip(roles, roles.dropFirst()).allSatisfy { $0.rank <= $1.rank }
}

/// 역할을 경계 막대의 경계로 나타낼 수 있는지. 순서가 섞였거나(`inOrder`) 중간 역할이 빈(`[초성][종성]`) 표본은
/// 단계 입력으로 복원한 것이라 `validBoundaries`를 지키는 경계가 없다. 획이 없으면 나타낼 것이 없어 맞는다고 본다.
public func fitsBar(_ roles: [Role], hasFinal: Bool) -> Bool {
    if roles.isEmpty { return true }
    let first = roles.filter { $0 == .l }.count
    let second = first + roles.filter { $0 == .v }.count
    return inOrder(roles) && validBoundaries(first: first, second: second, count: roles.count, hasFinal: hasFinal)
}

/// 경계 막대에서 칸 폭 단위 위치 `x`를 눌렀을 때 잡는 손잡이(1: 초성|중성, 2: 중성|종성). 가장 가까운 손잡이도
/// `reach`(칸 폭 단위)보다 멀면 0이다. 두 손잡이가 끝에서 겹치면 뒤 손잡이는 움직일 수 없으므로 앞 손잡이를 잡는다.
/// 받침 없는 음절은 앞 손잡이뿐이다.
public func grabHandle(x: Double, reach: Double, first: Int, second: Int, hasFinal: Bool) -> Int {
    let toFirst = abs(x - Double(first))
    let toSecond = hasFinal && second > first ? abs(x - Double(second)) : .infinity
    if min(toFirst, toSecond) > reach { return 0 }
    return toSecond < toFirst ? 2 : 1
}

/// 경계 막대에서 `handle`(1: 초성|중성, 2: 중성|종성) 손잡이를 칸 경계 `at`으로 끈 결과. 늘 `validBoundaries`를 지킨다.
/// 받침 없는 음절은 두 번째 손잡이가 없다(`second == count`).
public func dragBoundary(handle: Int, at: Int, first: Int, second: Int, count n: Int) -> (first: Int, second: Int) {
    switch handle {
    case 1: (min(max(at, 1), second == n ? n : second - 1), second)
    case 2: (first, min(max(at, min(first + 1, n)), n))
    default: (first, second)
    }
}

/// 경계 `first`·`second`로 나눴을 때 `i`번째 획의 역할.
public func roleAt(_ i: Int, first: Int, second: Int) -> Role {
    i < first ? .l : i < second ? .v : .t
}

/// 흐린 안내 글자. 한 번 입력의 역할 구역(Rust `font_core::guide`)은 화면에 그리지 않고 자동 나누기의 기준으로만 쓴다.
public enum RoleGuide {
    /// 흐린 안내 글자와 구역 표가 있는 음절인지. 없으면 안내 글자를 그리지 않는다(안내 글꼴에도 없다).
    public static func hasGhost(_ sample: SampleSpec) -> Bool {
        guideRegions(codepoint: sample.syllable, role: .l) != nil
    }
}
