import Foundation

/// 프로젝트 하나의 작성 상태. 저장 큐와 세션은 화면이 아니라 프로젝트 단위로 산다.
/// 작성 화면을 다시 열어도 저장소를 다시 열지 않고(배타 잠금 충돌 없음) 세션 상태가 유지된다.
public final class CaptureProject {
    public let session: CaptureSession
    public let saveQueue: SaveQueue
    private var isRestored = false

    public init(rootDir: URL, projectId: String, projectName: String, samples: [SampleSpec] = SampleSpec.prototype) {
        session = CaptureSession(samples: samples)
        saveQueue = SaveQueue(rootDir: rootDir, projectId: projectId, projectName: projectName)
    }

    /// 앱 실행 후 처음 한 번 저장소에서 세션을 복원한다. 이후 호출은 바로 완료된다.
    public func restoreIfNeeded(completion: @escaping (Result<Void, Error>) -> Void) {
        guard !isRestored else { return completion(.success(())) }
        saveQueue.loadResumeState { [weak self] result in
            guard let self else { return }
            completion(result.map { state in
                if !self.isRestored {
                    self.session.restore(from: state)
                    self.isRestored = true
                }
            })
        }
    }
}
