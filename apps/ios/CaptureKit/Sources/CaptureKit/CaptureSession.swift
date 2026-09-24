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
    public static let standard: [SampleSpec] = sampleGroups().flatMap { g in
        let label = g.supplementary ? "\(g.id)·보완" : g.id
        return g.syllables.map { SampleSpec(character: Character(Unicode.Scalar($0)!), groupLabel: label)! }
    }

    /// TODO 1단계 프로토타입: 배치 6종 + 겹받침. 테스트·기준 fixture용.
    public static let prototype: [SampleSpec] = "가고과각국곽값".compactMap { SampleSpec(character: $0) }
}

public enum CaptureSessionError: Error, Equatable {
    /// 획을 쓰는 중에는 역할·표본을 바꾸지 않는다.
    case strokeInProgress
    /// 현재 역할에 획이 없다. 사용자 확인 후 `force: true`로 다시 호출한다.
    case roleEmpty(Role)
    case noMoreRoles
    case noMoreSamples
}

/// 표본·역할 전환과 공통 명령 생성을 담당하는 UI 없는 상태 기계. 메인 스레드에서만 쓴다.
public final class CaptureSession {
    private struct RoleKey: Hashable {
        let sampleId: String
        let role: Role
    }

    public let samples: [SampleSpec]
    public private(set) var sampleIndex = 0
    public private(set) var roleIndex = 0
    /// 펜 다운 때 고정한 문맥. 도구 사용이 끝나면 비운다.
    private var pendingContext: StrokeContext?
    public var isStrokeActive: Bool { pendingContext != nil }
    private var nextOrder: [String: UInt32] = [:]
    private var activeStrokes: [RoleKey: [String]] = [:]

    public init(samples: [SampleSpec]) {
        precondition(!samples.isEmpty)
        self.samples = samples
    }

    /// 저장소의 이어 쓰기 상태로 순서 번호와 역할별 획 목록을 복원하고, 첫 미완료 표본의 첫 빈 역할로 이동한다.
    /// 순서 번호는 저장소가 실행 취소된 획까지 포함해 계산하므로 다시 쓰이지 않는다.
    public func restore(from state: ResumeState) {
        nextOrder = Dictionary(uniqueKeysWithValues: state.nextOrder.map { ($0.sampleId, $0.next) })
        activeStrokes = [:]
        for s in state.active {
            activeStrokes[RoleKey(sampleId: s.sampleId, role: s.role), default: []].append(s.strokeId)
        }
        pendingContext = nil
        let firstIncomplete = samples.firstIndex { sample in
            sample.roles.contains { activeStrokes[RoleKey(sampleId: sample.sampleId, role: $0)] == nil }
        }
        sampleIndex = firstIncomplete ?? samples.count - 1
        roleIndex = currentSample.roles.firstIndex { strokeIds(for: $0).isEmpty } ?? 0
    }

    public var currentSample: SampleSpec { samples[sampleIndex] }
    public var currentRole: Role { currentSample.roles[roleIndex] }
    public var isLastRole: Bool { roleIndex == currentSample.roles.count - 1 }

    public func strokeIds(for role: Role) -> [String] {
        activeStrokes[RoleKey(sampleId: currentSample.sampleId, role: role)] ?? []
    }

    // MARK: 획

    /// 펜 다운. 역할·표본·음절 칸을 이 시점에 고정한다.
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
            sampleId: s.sampleId, role: currentRole, syllable: s.syllable,
            layout: s.layout, cellRect: cellRect, toolWidth: toolWidth
        )
    }

    /// 확정 획을 기록하고 저장할 명령을 만든다. 획 ID·순서는 앱이 부여한다
    /// (`PKStroke.strokeID`는 iOS 27 이상 전용).
    public func commit(context: StrokeContext, convert: (_ strokeId: String, _ order: UInt32) -> Stroke) -> Command {
        let order = nextOrder[context.sampleId, default: 0]
        nextOrder[context.sampleId] = order + 1
        let strokeId = "\(context.sampleId)-\(UUID().uuidString.lowercased())"
        activeStrokes[RoleKey(sampleId: context.sampleId, role: context.role), default: []].append(strokeId)
        return .commitStroke(stroke: convert(strokeId, order))
    }

    /// 현재 역할의 마지막 획을 되돌린다. 없으면 `nil`.
    public func undoLast() throws -> Command? {
        guard !isStrokeActive else { throw CaptureSessionError.strokeInProgress }
        let key = RoleKey(sampleId: currentSample.sampleId, role: currentRole)
        guard let id = activeStrokes[key]?.popLast() else { return nil }
        return .undoStroke(strokeId: id)
    }

    /// 현재 역할의 획을 모두 비운다. 반환한 ID의 획을 캔버스에서도 지운다.
    public func rewriteRole() throws -> (command: Command, removed: [String]) {
        guard !isStrokeActive else { throw CaptureSessionError.strokeInProgress }
        let key = RoleKey(sampleId: currentSample.sampleId, role: currentRole)
        let removed = activeStrokes.removeValue(forKey: key) ?? []
        return (.rewriteRole(sampleId: key.sampleId, role: key.role), removed)
    }

    // MARK: 전환

    public func nextRole(force: Bool = false) throws {
        guard !isStrokeActive else { throw CaptureSessionError.strokeInProgress }
        guard !isLastRole else { throw CaptureSessionError.noMoreRoles }
        if !force, strokeIds(for: currentRole).isEmpty { throw CaptureSessionError.roleEmpty(currentRole) }
        roleIndex += 1
    }

    public func previousRole() throws {
        guard !isStrokeActive else { throw CaptureSessionError.strokeInProgress }
        guard roleIndex > 0 else { throw CaptureSessionError.noMoreRoles }
        roleIndex -= 1
    }

    /// 다음 표본. 비어 있는 역할이 있으면 확인을 요구한다.
    public func nextSample(force: Bool = false) throws {
        guard !isStrokeActive else { throw CaptureSessionError.strokeInProgress }
        guard sampleIndex + 1 < samples.count else { throw CaptureSessionError.noMoreSamples }
        if !force, let empty = currentSample.roles.first(where: { strokeIds(for: $0).isEmpty }) {
            throw CaptureSessionError.roleEmpty(empty)
        }
        sampleIndex += 1
        roleIndex = 0
    }
}

/// 배치 템플릿의 역할 영역(음절 칸 [0,1]², y 아래). 입력 안내용이며 획을 자르는 마스크가 아니다.
public enum RoleGuide {
    public static func region(role: Role, layout: SyllableLayout) -> CGRect {
        let top: CGFloat = layout.hasFinal ? 0.6 : 1.0
        switch (layout.vowel, role) {
        case (_, .t): return CGRect(x: 0, y: 0.6, width: 1, height: 0.4)
        case (.vertical, .l): return CGRect(x: 0, y: 0, width: 0.55, height: top)
        case (.vertical, .v): return CGRect(x: 0.55, y: 0, width: 0.45, height: top)
        case (.horizontal, .l): return CGRect(x: 0, y: 0, width: 1, height: top * 0.55)
        case (.horizontal, .v): return CGRect(x: 0, y: top * 0.55, width: 1, height: top * 0.45)
        case (.mixed, .l): return CGRect(x: 0, y: 0, width: 0.6, height: top * 0.55)
        // ㅘ처럼 오른쪽과 아래를 둘러싸므로 칸 전체(받침 영역 제외)를 가리킨다.
        case (.mixed, .v): return CGRect(x: 0, y: 0, width: 1, height: top)
        }
    }
}
