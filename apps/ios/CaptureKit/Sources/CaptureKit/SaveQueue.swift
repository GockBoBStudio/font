import Foundation
import PencilKit

/// 확정 획 저장 전용 직렬 큐. 저장소(`StoreHandle`)는 이 큐 안에서만 쓴다.
/// 예외는 폰트 생성뿐이다. 생성은 오래 걸리므로 별도 직렬 생성 큐에서 `generate`만 부른다
/// (`StoreHandle`은 스냅샷 읽기·게시 때만 내부 잠금을 잡으므로 그동안 저장이 막히지 않는다).
///
/// - 입력 콜백·메인 스레드는 `enqueue`로 넣기만 하고 완료를 기다리지 않는다.
/// - 명령은 넣은 순서대로 처리한다. 한 번에 넣은 명령 묶음(한 동작)은 한 트랜잭션으로 함께 커밋되거나 함께 남는다.
///   실패한 묶음과 그 뒤 묶음은 버리지 않고 대기열에 남기며, 다음 `enqueue`·`flush` 때 다시 시도한다.
///   예외: 역할 재배정의 대상 획이 없으면(`TargetNotFound`) 다시 시도해도 같으므로 재배정만 버리고 오류를 알린다.
///   재배정 하나 때문에 새 획이 저장되지 않고 대기열이 막히지 않게 한다.
/// - 원본 첨부 실패는 명령 대기열을 막지 않는다. 별도 목록에 두고 매번 다시 시도한다.
/// - 작업이 남아 있으면 `retryInterval` 뒤에 스스로 다시 시도한다. 입력이 막혀 `enqueue`가 없어도 대기열이 빈다.
/// - 커밋되지 않은 묶음이 `maxPendingCommands`개 이상이면 `Status.backlogged`다. `enqueue`는 거부하지 않으며,
///   작성 화면이 다음 입력을 막는다.
/// - 읽기(`load*`)는 명령 대기열이 비어 있을 때만 성공한다. 커밋되지 않은 획이 빠진 결과를 돌려주지 않는다.
/// - 저장소 열기에 실패하면 다음 시도 때 다시 연다.
/// - `request_id`는 넣을 때 정하므로 재시도해도 한 번만 적용된다.
public final class SaveQueue: @unchecked Sendable {
    /// 평소 대기량은 0~1이다. 저장이 계속 실패할 때 잃을 수 있는 획을 두 음절 정도로 묶는다. Android와 같은 값.
    /// 묶음 수로 센다. 획 하나의 저장과 역할 재배정은 한 묶음이라 대략 획 수다.
    public static let maxPendingCommands = 20

    public struct Status: Equatable {
        /// 커밋되지 않은 묶음과 원본 첨부 대기 수.
        public var pending: Int
        public var revision: UInt64
        public var lastError: String?
        /// 커밋되지 않은 묶음이 한도에 닿았다. 원본 첨부 대기는 세지 않는다(획은 이미 커밋됐다).
        public var backlogged: Bool
    }

    /// 한 사용자 동작이 만든 명령들. 저장소에 한 트랜잭션으로 적용한다.
    private struct PendingBatch {
        let commands: [Command]
        /// 묶음 안 `CommitStroke` 획의 원본. 직렬화는 입력 경로가 아니라 저장 큐에서 한다.
        let nativeOriginal: PKStroke?
        let requestIds: [String]

        init(commands: [Command], nativeOriginal: PKStroke?, requestIds: [String]? = nil) {
            self.commands = commands
            self.nativeOriginal = nativeOriginal
            self.requestIds = requestIds ?? commands.map { _ in UUID().uuidString.lowercased() }
        }

        /// 역할 재배정을 뺀 묶음. 남은 명령의 요청 ID는 그대로라 이미 적용됐는지 저장소가 알아본다.
        func withoutReassign() -> PendingBatch {
            let keep = commands.indices.filter {
                if case .assignRoles = commands[$0] { return false }
                return true
            }
            return PendingBatch(commands: keep.map { commands[$0] }, nativeOriginal: nativeOriginal, requestIds: keep.map { requestIds[$0] })
        }
    }

    /// 공통 획은 커밋됐지만 원본 첨부가 실패한 항목. 직렬화는 한 번만 한다.
    private struct PendingAttachment {
        let strokeId: String
        let data: Data
    }

    private let queue = DispatchQueue(label: "app.songeulkkol.save", qos: .userInitiated)
    /// 생성은 저장 큐를 막지 않도록 따로 돈다. 사용자가 결과를 기다리므로 우선순위는 저장과 같다.
    private let generation = DispatchQueue(label: "app.songeulkkol.generation", qos: .userInitiated)
    private let rootDir: URL
    private let projectId: String
    private let projectName: String
    private let openStore: (String) throws -> StoreHandle
    private let retryInterval: TimeInterval
    // 아래는 queue 안에서만 접근한다.
    private var retryScheduled = false
    private var store: StoreHandle?
    private var revision: UInt64 = 0
    private var batches: [PendingBatch] = []
    private var attachments: [PendingAttachment] = []
    private var commandError: String?
    private var attachmentError: String?

    /// 저장 상태 구독. 메인 스레드에서 설정·호출되며, 설정하는 즉시 마지막 상태를 한 번 전달한다.
    public var onStatus: ((Status) -> Void)? {
        didSet { if let lastStatus { onStatus?(lastStatus) } }
    }

    /// 메인 스레드 전용.
    private var lastStatus: Status?

    /// `openStore`·`retryInterval`은 테스트에서 실패를 주입하거나 재시도를 앞당길 때만 바꾼다.
    public init(
        rootDir: URL, projectId: String, projectName: String, retryInterval: TimeInterval = 1,
        openStore: @escaping (String) throws -> StoreHandle = { try StoreHandle.open(rootDir: $0) }
    ) {
        self.rootDir = rootDir
        self.projectId = projectId
        self.projectName = projectName
        self.retryInterval = retryInterval
        self.openStore = openStore
        queue.async { [self] in drain() }
    }

    public func enqueue(_ command: Command, nativeOriginal: PKStroke? = nil) {
        enqueue([command], nativeOriginal: nativeOriginal)
    }

    /// 한 동작의 명령들을 함께 저장한다. 중간에 멈춰도 일부만 저장되지 않는다.
    public func enqueue(_ commands: [Command], nativeOriginal: PKStroke? = nil) {
        guard !commands.isEmpty else { return }
        let pending = PendingBatch(commands: commands, nativeOriginal: nativeOriginal)
        queue.async { [self] in
            batches.append(pending)
            drain()
        }
    }

    /// 대기 작업을 다시 시도한다. 화면을 떠날 때·백그라운드 진입 시 호출한다.
    /// `completion`은 메인 스레드에서 남은 작업 수와 함께 호출된다.
    public func flush(completion: ((Int) -> Void)? = nil) {
        queue.async { [self] in
            drain()
            let pending = batches.count + attachments.count
            if let completion { DispatchQueue.main.async { completion(pending) } }
        }
    }

    /// 대기 작업을 먼저 처리한 뒤 이어 쓰기 상태를 읽는다. `completion`은 메인 스레드에서 호출된다.
    public func loadResumeState(completion: @escaping (Result<ResumeState, Error>) -> Void) {
        read({ store, projectId in try store.resumeState(projectId: projectId) }, completion: completion)
    }

    /// 대기 작업을 먼저 처리한 뒤 표본 하나의 획을 원본과 함께 읽는다.
    /// `transform`은 저장 큐에서 실행되므로 원본 디코딩 같은 무거운 변환을 메인 스레드 밖에서 끝낼 수 있다.
    public func loadSample<T>(
        _ sampleId: String,
        transform: @escaping ([SavedStroke]) -> T,
        completion: @escaping (Result<T, Error>) -> Void
    ) {
        read({ store, projectId in transform(try store.sampleStrokes(projectId: projectId, sampleId: sampleId)) },
             completion: completion)
    }

    private func read<T>(_ body: @escaping (StoreHandle, String) throws -> T, completion: @escaping (Result<T, Error>) -> Void) {
        queue.async { [self] in
            drain()
            let result = Result { try body(try settledStore(), projectId) }
            DispatchQueue.main.async { completion(result) }
        }
    }

    /// 대기 명령을 모두 커밋한 뒤 그 리비전의 획으로 폰트를 만든다. `completion`은 메인 스레드에서 호출된다.
    /// 생성 중 획이 더 커밋되면 결과는 게시되지 않고 `BridgeError.Superseded`가 된다.
    public func generate(family: String, completion: @escaping (Result<GeneratedFont, Error>) -> Void) {
        queue.async { [self] in
            drain()
            let store: StoreHandle
            do {
                store = try settledStore()
            } catch {
                return DispatchQueue.main.async { completion(.failure(error)) }
            }
            generation.async { [projectId] in
                let result = Result { () throws -> GeneratedFont in
                    let r = try store.generate(projectId: projectId, family: family)
                    return GeneratedFont(data: r.ttf, revision: r.revision, report: r.report)
                }
                DispatchQueue.main.async { completion(result) }
            }
        }
    }

    /// 모든 명령이 커밋된 저장소. 커밋되지 않은 획이 빠진 결과를 읽거나 생성하지 않게 한다. queue 안에서만 부른다.
    private func settledStore() throws -> StoreHandle {
        guard let store else { throw SaveQueueError.storeUnavailable }
        guard batches.isEmpty else { throw SaveQueueError.pendingCommands(batches.count) }
        return store
    }

    /// 테스트용: 지금까지 넣은 작업이 끝날 때까지 기다린다. 메인 스레드 입력 경로에서 부르지 않는다.
    public func waitUntilIdle() {
        queue.sync {}
    }

    private func drain() {
        defer {
            report()
            scheduleRetry()
        }
        guard let store = openStoreIfNeeded() else { return }
        commandError = nil
        while let pending = batches.first {
            do {
                let applied = try apply(pending, store: store)
                batches.removeFirst()
                // 묶음은 함께 적용되므로 중복 여부도 모두 같다.
                let commit = pending.commands.lazy.compactMap { command -> Stroke? in
                    if case let .commitStroke(stroke) = command { return stroke }
                    return nil
                }.first
                if let commit, let original = pending.nativeOriginal, applied.first?.duplicate == false {
                    attachments.append(PendingAttachment(strokeId: commit.strokeId, data: StrokeConverter.nativeOriginal(original)))
                }
            } catch {
                commandError = describe(error)
                // 대상 획이 없으면 다시 시도해도 같은 결과다. 역할 재배정 때문이면 재배정만 버리고 나머지(새 획 저장)는 살린다.
                guard case BridgeError.TargetNotFound = error else { break }
                let reduced = pending.withoutReassign()
                if reduced.commands.count == pending.commands.count { break }
                batches.removeFirst()
                if !reduced.commands.isEmpty { batches.insert(reduced, at: 0) }
            }
        }
        retryAttachments(store: store)
    }

    /// 남은 작업이 있으면 한 번만 예약한다. queue 안에서만 부른다.
    private func scheduleRetry() {
        guard !retryScheduled, !batches.isEmpty || !attachments.isEmpty else { return }
        retryScheduled = true
        queue.asyncAfter(deadline: .now() + retryInterval) { [weak self] in
            guard let self else { return }
            retryScheduled = false
            drain()
        }
    }

    /// 원본 첨부 실패는 공통 획 커밋을 되돌리지 않는다. 실패한 첨부만 남겨 다음에 다시 시도한다.
    private func retryAttachments(store: StoreHandle) {
        attachmentError = nil
        attachments = attachments.filter { item in
            do {
                try store.attachNativeOriginal(projectId: projectId, strokeId: item.strokeId, bytes: item.data)
                return false
            } catch {
                attachmentError = "원본 " + describe(error)
                return true
            }
        }
    }

    /// 묶음의 봉투는 리비전을 하나씩 늘려 만든다(저장소가 명령마다 리비전을 올린다).
    private func apply(_ batch: PendingBatch, store: StoreHandle) throws -> [AppliedCommand] {
        let envelopes = { (revision: UInt64) in
            batch.commands.enumerated().map { i, command in
                CommandEnvelope(
                    schemaVersion: schemaVersion(), projectId: self.projectId, revision: revision + UInt64(i),
                    requestId: batch.requestIds[i], command: command
                )
            }
        }
        let applied: [AppliedCommand]
        do {
            applied = try store.applyAll(envelopes: envelopes(revision))
        } catch BridgeError.StaleRevision {
            // 저장 주체는 이 큐 하나뿐이므로 보통 일어나지 않는다. 현재 리비전으로 한 번만 다시 시도한다.
            revision = try store.revision(projectId: projectId)
            applied = try store.applyAll(envelopes: envelopes(revision))
        }
        if let last = applied.last { revision = last.revision }
        return applied
    }

    private func openStoreIfNeeded() -> StoreHandle? {
        if let store { return store }
        do {
            try FileManager.default.createDirectory(at: rootDir, withIntermediateDirectories: true)
            let store = try openStore(rootDir.path)
            try store.createProjectIfMissing(projectId: projectId, name: projectName)
            revision = try store.revision(projectId: projectId)
            self.store = store
            return store
        } catch {
            commandError = describe(error)
            return nil
        }
    }

    private func report() {
        let status = Status(
            pending: batches.count + attachments.count, revision: revision, lastError: commandError ?? attachmentError,
            backlogged: batches.count >= Self.maxPendingCommands
        )
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            lastStatus = status
            onStatus?(status)
        }
    }

    /// 오류 메시지에 획·파일 내용을 넣지 않는다.
    private func describe(_ error: Error) -> String {
        switch error {
        case let BridgeError.StaleRevision(expected, actual): return "리비전 불일치 (\(expected) ≠ \(actual))"
        case BridgeError.TargetNotFound: return "저장 실패: 대상 획 없음"
        case let BridgeError.Store(detail): return "저장 실패: \(detail)"
        default: return "저장 실패: \(type(of: error))"
        }
    }
}

/// 생성·검증을 통과한 폰트. 저장소 파일은 다음 생성 때 교체되므로 바이트를 들고 다닌다.
public struct GeneratedFont {
    public let data: Data
    /// 생성에 쓴 스냅샷의 리비전.
    public let revision: UInt64
    public let report: GenerationReport
}

public enum SaveQueueError: Error, Equatable {
    case storeUnavailable
    /// 아직 커밋되지 않은 묶음이 있어 저장소 내용이 화면 상태와 다르다.
    case pendingCommands(Int)
}
