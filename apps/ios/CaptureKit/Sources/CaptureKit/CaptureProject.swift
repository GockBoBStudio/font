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

    public init(rootDir: URL, projectId: String, projectName: String, samples: [SampleSpec] = SampleSpec.standard) {
        mainSession = CaptureSession(samples: samples)
        session = mainSession
        saveQueue = SaveQueue(rootDir: rootDir, projectId: projectId, projectName: projectName)
    }

    /// 앱 실행 후 처음 한 번 저장소에서 세션을 복원한다. 이후 호출은 바로 완료된다.
    public func restoreIfNeeded(completion: @escaping (Result<Void, Error>) -> Void) {
        guard !isRestored else { return completion(.success(())) }
        saveQueue.loadResumeState { [weak self] result in
            guard let self else { return }
            completion(result.map { state in
                if !self.isRestored {
                    self.mainSession.restore(from: state)
                    self.isRestored = true
                }
            })
        }
    }

    /// 글자 고치기: `character`를 새 표본 ID로 다시 쓰는 세션으로 바꾼다. 이전에 쓴 표본은 그대로 남고, 슬롯마다 가장 나중에 쓴 표본이 조합에 쓰인다.
    /// 음절이 아니면 `false`. 진행 중이던 고치기가 있으면 그 세션을 버리고 새로 시작한다.
    @discardableResult
    public func beginFix(_ character: Character, now: Date = Date()) -> Bool { beginFix([character], groupLabel: "고치기", now: now) }

    /// 「써 주세요」: 여러 글자를 차례로 쓰는 고치기 세션. 글자마다 새 표본 ID라 슬롯 원본을 새로 쓴 것으로 바꾼다.
    /// 하나라도 음절이 아니거나 목록이 비면 `false`이고 세션은 바뀌지 않는다.
    @discardableResult
    public func beginFix(_ characters: [Character], groupLabel: String, now: Date = Date()) -> Bool {
        var seen = Set<Character>()
        var specs: [SampleSpec] = []
        let stamp = Int(now.timeIntervalSince1970 * 1000)
        for c in characters where seen.insert(c).inserted {
            guard let base = SampleSpec(character: c, groupLabel: groupLabel), let scalar = c.unicodeScalars.first else { return false }
            specs.append(base.withSampleId(String(format: "fix-%04X-%ld", scalar.value, stamp)))
        }
        guard !specs.isEmpty else { return false }
        session = CaptureSession(samples: specs)
        return true
    }

    /// 고치기를 마치고 원래 작성 세션으로 돌아간다.
    public func endFix() { session = mainSession }
}
