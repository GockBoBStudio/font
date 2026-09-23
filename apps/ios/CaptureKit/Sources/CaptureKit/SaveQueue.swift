import Foundation
import PencilKit

/// 확정 획 저장 전용 직렬 큐. 저장소(`StoreHandle`)는 이 큐 안에서만 쓴다.
///
/// - 입력 콜백·메인 스레드는 `enqueue`로 넣기만 하고 완료를 기다리지 않는다.
/// - 명령은 넣은 순서대로 적용한다. 실패한 명령과 그 뒤 명령은 버리지 않고 대기열에 남긴다.
/// - `request_id`는 넣을 때 정하므로 재시도해도 한 번만 적용된다.
public final class SaveQueue: @unchecked Sendable {
    public struct Status: Equatable {
        public var pending: Int
        public var revision: UInt64
        public var lastError: String?
    }

    private struct Item {
        let requestId: String
        let command: Command
        /// 원본 직렬화는 입력 경로가 아니라 저장 큐에서 한다.
        let nativeOriginal: PKStroke?
    }

    private let queue = DispatchQueue(label: "app.songeulkkol.save", qos: .userInitiated)
    private let projectId: String
    private let onStatus: (Status) -> Void
    // 아래는 queue 안에서만 접근한다.
    private var store: StoreHandle?
    private var revision: UInt64 = 0
    private var items: [Item] = []
    private var lastError: String?

    /// 저장소 열기도 큐에서 한다. `onStatus`는 메인 스레드에서 호출된다.
    public init(rootDir: URL, projectId: String, projectName: String, onStatus: @escaping (Status) -> Void) {
        self.projectId = projectId
        self.onStatus = onStatus
        queue.async { [self] in
            do {
                try FileManager.default.createDirectory(at: rootDir, withIntermediateDirectories: true)
                let store = try StoreHandle.open(rootDir: rootDir.path)
                try store.createProjectIfMissing(projectId: projectId, name: projectName)
                revision = try store.revision(projectId: projectId)
                self.store = store
            } catch {
                lastError = describe(error)
            }
            drain()
        }
    }

    public func enqueue(_ command: Command, nativeOriginal: PKStroke? = nil) {
        let item = Item(requestId: UUID().uuidString.lowercased(), command: command, nativeOriginal: nativeOriginal)
        queue.async { [self] in
            items.append(item)
            drain()
        }
    }

    /// 테스트·종료 처리용: 지금까지 넣은 작업이 끝날 때까지 기다린다. 메인 스레드 입력 경로에서 부르지 않는다.
    public func waitUntilIdle() {
        queue.sync {}
    }

    /// 테스트·복원용. 큐 안에서 읽는다.
    public func activeStrokes() throws -> [Stroke] {
        try queue.sync {
            guard let store else { throw SaveQueueError.storeUnavailable }
            return try store.activeStrokes(projectId: projectId)
        }
    }

    private func drain() {
        defer { report() }
        guard let store else { return }
        while let item = items.first {
            do {
                try apply(item, store: store)
                items.removeFirst()
                lastError = nil
            } catch {
                lastError = describe(error)
                return
            }
        }
    }

    private func apply(_ item: Item, store: StoreHandle) throws {
        let envelope = { (revision: UInt64) in
            CommandEnvelope(
                schemaVersion: schemaVersion(), projectId: self.projectId, revision: revision,
                requestId: item.requestId, command: item.command
            )
        }
        let applied: AppliedCommand
        do {
            applied = try store.apply(envelope: envelope(revision))
        } catch BridgeError.StaleRevision {
            // 저장 주체는 이 큐 하나뿐이므로 보통 일어나지 않는다. 현재 리비전으로 한 번만 다시 시도한다.
            revision = try store.revision(projectId: projectId)
            applied = try store.apply(envelope: envelope(revision))
        }
        revision = applied.revision
        if case let .commitStroke(stroke) = item.command, let original = item.nativeOriginal, !applied.duplicate {
            // 원본 첨부 실패는 공통 획 커밋을 되돌리지 않는다. 오류만 알린다.
            do {
                try store.attachNativeOriginal(
                    projectId: projectId, strokeId: stroke.strokeId, bytes: StrokeConverter.nativeOriginal(original)
                )
            } catch {
                lastError = describe(error)
            }
        }
    }

    private func report() {
        let status = Status(pending: items.count, revision: revision, lastError: lastError)
        DispatchQueue.main.async { [onStatus] in onStatus(status) }
    }

    /// 오류 메시지에 획·파일 내용을 넣지 않는다.
    private func describe(_ error: Error) -> String {
        switch error {
        case let BridgeError.StaleRevision(expected, actual): return "리비전 불일치 (\(expected) ≠ \(actual))"
        case let BridgeError.Store(detail): return "저장 실패: \(detail)"
        default: return "저장 실패: \(type(of: error))"
        }
    }
}

public enum SaveQueueError: Error {
    case storeUnavailable
}
