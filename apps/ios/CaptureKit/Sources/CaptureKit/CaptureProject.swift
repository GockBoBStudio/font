import Foundation

/// 프로젝트 하나의 작성 상태. 저장 큐와 세션은 화면이 아니라 프로젝트 단위로 산다.
/// 작성 화면을 다시 열어도 저장소를 다시 열지 않고(배타 잠금 충돌 없음) 세션 상태가 유지된다.
public final class CaptureProject {
    private let mainSession: CaptureSession
    /// 지금 작성 중인 세션. 글자 고치기 중에는 고칠 글자만 든 세션이다(`beginFix`).
    public private(set) var session: CaptureSession
    public var isFixing: Bool { session !== mainSession }
    public let saveQueue: SaveQueue
    private var isRestored = false
    /// 진행 상태가 바뀔 때마다 부른다(홈 카드가 「검수 중」 같은 상태를 보이려고 미러한다).
    private let onProgress: (Progress) -> Void

    /// 앱이 종료돼도 이어 할 수 있게 저장소에 적어 둔 단계(`Progress`). 복원이 끝나면 저장된 값이다.
    public private(set) var progress = Progress()

    /// 앱을 다시 켠 뒤 처음 복원에서 읽은, 아직 이어 하지 않은 단계. 화면이 다시 만들어져도 한 번만 이어 하게 `takeResumable`이 비운다.
    private var resumable: Progress?

    /// 이어 할 단계를 한 번만 돌려준다(화면 재생성에서 생성·조합이 또 돌지 않게). 없으면 nil.
    public func takeResumable() -> Progress? {
        defer { resumable = nil }
        return resumable
    }

    public init(rootDir: URL, projectId: String, projectName: String, samples: [SampleSpec] = SampleSpec.standard,
                onProgress: @escaping (Progress) -> Void = { _ in }) {
        mainSession = CaptureSession(samples: samples)
        session = mainSession
        saveQueue = SaveQueue(rootDir: rootDir, projectId: projectId, projectName: projectName)
        self.onProgress = onProgress
    }

    /// 단계를 바꾸고 저장한다. 저장 큐에서 차례로 쓴다.
    public func setProgress(_ next: Progress) {
        progress = next
        saveQueue.saveProgress(next)
        onProgress(next)
    }

    /// 앱 실행 후 처음 한 번 저장소에서 세션을 복원한다. 이후 호출은 바로 완료된다.
    /// 다시 쓰기 중에 종료됐으면 같은 표본 ID로 다시 쓰기 세션도 되살린다(이미 쓴 획은 저장소에 있다).
    public func restoreIfNeeded(completion: @escaping (Result<Void, Error>) -> Void) {
        guard !isRestored else { return completion(.success(())) }
        saveQueue.loadResumeState { [weak self] result in
            guard let self else { return }
            saveQueue.loadProgress { [weak self] saved in
                guard let self else { return }
                completion(result.map { state in
                    if !self.isRestored {
                        self.mainSession.restore(from: state)
                        self.progress = saved
                        self.resumable = saved
                        // 다시 쓰기 목록을 되살리지 못하면 홈 카드가 계속 「이어서 하기」로 남지 않게 단계를 되돌린다.
                        let fixing = saved.stage == .fixing || saved.stage == .finishing
                        if fixing, !(saved.fix.map { self.restoreFix($0, state) } ?? false) {
                            self.resumable = nil
                            self.setProgress(Progress())
                        }
                        self.isRestored = true
                    }
                })
            }
        }
    }

    private func restoreFix(_ fix: FixPlan, _ state: ResumeState) -> Bool {
        let chars = Array(fix.characters)
        let specs = chars.enumerated().compactMap { i, c -> SampleSpec? in
            guard i < fix.sampleIds.count else { return nil }
            return SampleSpec(character: c, groupLabel: fix.groupLabel)?.withSampleId(fix.sampleIds[i])
        }
        guard specs.count == fix.sampleIds.count else { return false }
        let restored = CaptureSession(samples: specs)
        restored.restore(from: state)
        session = restored
        return true
    }

    /// 글자 고치기: `character`를 새 표본 ID로 다시 쓰는 세션으로 바꾼다. 이전에 쓴 표본은 그대로 남고, 슬롯마다 가장 나중에 쓴 표본이 조합에 쓰인다.
    /// 음절이 아니면 `false`. 진행 중이던 고치기가 있으면 그 세션을 버리고 새로 시작한다.
    @discardableResult
    public func beginFix(_ character: Character, now: Date = Date()) -> Bool { beginFix([character], groupLabel: "고치기", now: now) }

    /// 「써 주세요」: 여러 글자를 차례로 쓰는 고치기 세션. 글자마다 새 표본 ID라 슬롯 원본을 새로 쓴 것으로 바꾼다.
    /// 하나라도 음절이 아니거나 목록이 비면 `false`이고 세션은 바뀌지 않는다.
    @discardableResult
    /// `review`는 검수에서 시작할 때 그 화면에서 고른 조각이다. 진행 상태에 남겨 두어 다시 쓰기를 취소하면 `cancelFix`가 검수로 되돌린다.
    public func beginFix(_ characters: [Character], groupLabel: String, review: [Int]? = nil, now: Date = Date()) -> Bool {
        var seen = Set<Character>()
        var specs: [SampleSpec] = []
        let stamp = Int(now.timeIntervalSince1970 * 1000)
        for c in characters where seen.insert(c).inserted {
            guard let base = SampleSpec(character: c, groupLabel: groupLabel), let scalar = c.unicodeScalars.first else { return false }
            specs.append(base.withSampleId(String(format: "fix-%04X-%ld", scalar.value, stamp)))
        }
        guard !specs.isEmpty else { return false }
        session = CaptureSession(samples: specs)
        // 앱이 종료돼도 같은 글자·표본 ID로 이어 쓰게 목록을 저장한다.
        let plan = FixPlan(characters: specs.map(\.character).joined(), sampleIds: specs.map(\.sampleId), groupLabel: groupLabel)
        setProgress(Progress(stage: .fixing, selected: review ?? [], fix: plan, touched: review != nil))
        return true
    }

    /// 고치기를 마치고 원래 작성 세션으로 돌아간다.
    public func endFix() { session = mainSession }

    /// 다시 쓰기를 그만두고 이전 단계로 돌아간다. 검수에서 시작했으면 그때 고른 조각 그대로 검수로, 아니면 이미 만든 폰트(`built`)가
    /// 있을 때 완성으로, 없을 때 작성으로 돌아간다.
    public func cancelFix(built: Bool) {
        endFix()
        if progress.stage == .fixing, progress.touched {
            setProgress(Progress(stage: .review, selected: progress.selected, touched: true))
        } else {
            setProgress(Progress(stage: built ? .done : .writing))
        }
    }
}
