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
    /// 아직 저장소에 쓰지 못한 가장 최근 진행 상태. 쓰는 데 성공할 때까지 다음 재시도에서 다시 쓴다.
    private var pendingProgress: Progress?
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
        generating({ store, projectId in
            let r = try store.generate(projectId: projectId, family: family)
            return GeneratedFont(data: r.ttf, revision: r.revision, report: r.report)
        }, completion: completion)
    }

    /// 대기 명령을 모두 커밋한 뒤 생성 큐에서 `body`를 돌려 결과를 메인으로 넘기는 뼈대. 생성·AI 생성·다시 조합이 함께 쓴다.
    /// 대기 명령이 남아 있으면 저장소 내용이 화면 상태와 다르므로 `body`는 돌지 않고 `SaveQueueError`로 끝난다.
    private func generating(_ body: @escaping (StoreHandle, String) throws -> GeneratedFont, completion: @escaping (Result<GeneratedFont, Error>) -> Void) {
        queue.async { [self] in
            drain()
            let store: StoreHandle
            do {
                store = try settledStore()
            } catch {
                return DispatchQueue.main.async { completion(.failure(error)) }
            }
            generation.async { [projectId] in
                let result = Result { try body(store, projectId) }
                DispatchQueue.main.async { completion(result) }
            }
        }
    }

    /// AI 생성(분할 모델 판). 화면에 그린 그대로의 비트맵으로 입력을 만들고(`render`), 기기 안 모델(`request`)이 글자를 만들면
    /// 응답의 계획 음절을 분할 모델(`segment`)에 돌려 조합한다(`aiInput` → `segPlan` → `buildComposedFontSeg`).
    /// 모델은 생성 큐에서 돌고, 그사이 획이 더 커밋되면 결과는 게시되지 않고 `BridgeError.Superseded`가 된다.
    /// `render`는 저장된 획을 역할 집합만 그려 `FRAME_SIZE`² 회색조(0 검정 잉크)로 돌려준다(PencilKit 렌더링은 호스트가 한다).
    public func generateComposedSeg(
        family: String,
        render: @escaping ([SavedStroke], Set<Role>) -> [UInt8],
        request: @escaping (Data) throws -> Data,
        segment: @escaping (_ response: Data, _ codepoints: [UInt32]) throws -> [SegOutput],
        completion: @escaping (Result<GeneratedFont, Error>) -> Void
    ) {
        generating({ store, projectId in
            let started = CFAbsoluteTimeGetCurrent()
            let bitmaps = try Self.inkBitmaps(store, projectId, render)
            let input = try store.aiInput(projectId: projectId, bitmaps: bitmaps)
            let requested = CFAbsoluteTimeGetCurrent()
            let response = try request(input.input)
            let built = CFAbsoluteTimeGetCurrent()
            let outputs = try segment(response, try store.segPlan(projectId: projectId, response: response))
            let r = try store.buildComposedFontSeg(projectId: projectId, family: family, revision: input.revision, response: response, outputs: outputs, bitmaps: bitmaps)
            let done = CFAbsoluteTimeGetCurrent()
            return GeneratedFont(
                data: r.generation.ttf, revision: r.generation.revision, report: r.generation.report,
                ai: AiSummary(mapped: r.generation.report.mapped.count, totalSeconds: done - started, modelSeconds: built - requested, composeSeconds: done - built),
                askSlots: r.askSlots
            )
        }, completion: completion)
    }

    /// 글자 고치기: 대기 명령을 모두 커밋한 뒤 보관한 AI 응답과 현재 활성 획으로 조합만 다시 한다(`rebuildComposedFont`).
    /// 기기 안 모델은 다시 돌리지 않는다. 그사이 획이 더 커밋되면 결과는 게시되지 않고 `BridgeError.Superseded`가 된다.
    /// 쓴 슬롯은 화면 비트맵(필압 굵기 포함)에서 딴다. 만들 때와 다시 만들 때 굵기가 어긋나지 않게 한다.
    public func rebuildComposed(
        family: String, render: @escaping ([SavedStroke], Set<Role>) -> [UInt8],
        completion: @escaping (Result<GeneratedFont, Error>) -> Void
    ) {
        generating({ store, projectId in
            let started = CFAbsoluteTimeGetCurrent()
            let r = try store.rebuildComposedFont(projectId: projectId, family: family, bitmaps: try Self.inkBitmaps(store, projectId, render))
            let seconds = CFAbsoluteTimeGetCurrent() - started
            return GeneratedFont(
                data: r.ttf, revision: r.revision, report: r.report,
                ai: AiSummary(mapped: r.report.mapped.count, totalSeconds: seconds, modelSeconds: 0, composeSeconds: seconds)
            )
        }, completion: completion)
    }

    /// 사용자에게 보여 줄 검수 글자(조각을 새로 맞춘 글자, 코드 포인트 순). 대기 작업을 먼저 처리한 뒤 읽는다.
    public func reviewChars(completion: @escaping (Result<String, Error>) -> Void) {
        read({ store, projectId in Self.string(try store.reviewChars(projectId: projectId)) }, completion: completion)
    }

    /// 검수에서 고른 글자 `touched`의 초·중·종성 조각을 만든 글자, 곧 다시 쓸 글자(`StoreHandle.rewriteChars`).
    public func rewriteChars(_ touched: String, completion: @escaping (Result<String, Error>) -> Void) {
        let cps = touched.unicodeScalars.map(\.value)
        read({ store, projectId in Self.string(try store.rewriteChars(projectId: projectId, touched: cps)) }, completion: completion)
    }

    /// 진행 상태를 저장한다(`Progress`). 저장 큐에서 차례로 쓰므로 호출한 순서대로 남는다. 실패해도 하던 일은 막지 않는다.
    public func saveProgress(_ progress: Progress) {
        queue.async { [self] in
            pendingProgress = progress
            writeProgress()
            scheduleRetry()
        }
    }

    /// 보관한 진행 상태를 쓴다. 저장소만 열려 있으면 되므로(대기 중인 획 명령이 남아 있어도) `settledStore`가 아니라 열기만 한다.
    /// 실패하면 값을 남겨 두어 재시도(`scheduleRetry`)가 다시 쓴다. 더 새 값이 그사이 들어왔으면 그것을 남긴다. queue 안에서만 부른다.
    private func writeProgress() {
        guard let progress = pendingProgress, let store = openStoreIfNeeded() else { return }
        if (try? store.setProgress(projectId: projectId, body: progress.encode())) != nil, pendingProgress == progress { pendingProgress = nil }
    }

    /// 저장한 진행 상태. 없거나 못 읽으면 아무것도 하지 않던 상태다.
    public func loadProgress(completion: @escaping (Progress) -> Void) {
        read({ store, projectId in Progress.decode(try store.progress(projectId: projectId)) }, completion: { completion((try? $0.get()) ?? Progress()) })
    }

    /// 검수에서 고른 조각(`slotIds`, `slotIdsOf`의 번호)만 만든 글자, 곧 다시 쓸 글자(`StoreHandle.rewriteSlots`). 고르지 않은 부분의 출처는 넣지 않는다.
    public func rewriteSlots(_ slotIds: [Int32], completion: @escaping (Result<String, Error>) -> Void) {
        read({ store, projectId in Self.string(try store.rewriteSlots(projectId: projectId, slotIds: slotIds.map(UInt32.init))) }, completion: completion)
    }

    /// 검수용 역할별 폰트(초성·중성·종성 순 TTF). 없으면 빈 목록이다(`StoreHandle.reviewRoleFonts`).
    public func reviewRoleFonts(completion: @escaping (Result<[Data], Error>) -> Void) {
        read({ store, projectId in try store.reviewRoleFonts(projectId: projectId) }, completion: completion)
    }

    private static func string(_ codepoints: [UInt32]) -> String {
        String(String.UnicodeScalarView(codepoints.compactMap(Unicode.Scalar.init)))
    }

    /// 활성 획이 있는 표본·역할마다 비트맵 한 장(Android `inkBitmaps`와 같다).
    private static func inkBitmaps(_ store: StoreHandle, _ projectId: String, _ render: ([SavedStroke], Set<Role>) -> [UInt8]) throws -> [SampleBitmap] {
        var rolesBySample: [(String, [Role])] = []
        for stroke in try store.activeStrokes(projectId: projectId) {
            if let i = rolesBySample.firstIndex(where: { $0.0 == stroke.sampleId }) {
                if !rolesBySample[i].1.contains(stroke.role) { rolesBySample[i].1.append(stroke.role) }
            } else {
                rolesBySample.append((stroke.sampleId, [stroke.role]))
            }
        }
        return try rolesBySample.flatMap { sampleId, roles -> [SampleBitmap] in
            let saved = try store.sampleStrokes(projectId: projectId, sampleId: sampleId)
            return roles.map { SampleBitmap(sampleId: sampleId, role: $0, pixels: Data(render(saved, [$0]))) }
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
            writeProgress()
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
        guard !retryScheduled, !batches.isEmpty || !attachments.isEmpty || pendingProgress != nil else { return }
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
    /// 기기 안 AI 생성의 요약(AI 흐름에서만 있다).
    public var ai: AiSummary?
    /// 조각을 떼지 못한 슬롯(AI 흐름에서만 채워진다).
    public var askSlots: [String] = []

    public init(data: Data, revision: UInt64, report: GenerationReport, ai: AiSummary? = nil, askSlots: [String] = []) {
        self.data = data
        self.revision = revision
        self.report = report
        self.ai = ai
        self.askSlots = askSlots
    }
}

/// AI 생성에 걸린 시간과 조합한 글자 수(Android `AiSummary`와 같다).
public struct AiSummary: Equatable {
    public let mapped: Int
    public let totalSeconds: Double
    /// 모델이 글자를 만든 시간(인코더·디코더).
    public let modelSeconds: Double
    /// 분할과 조합에 걸린 시간.
    public let composeSeconds: Double
}

public enum SaveQueueError: Error, Equatable {
    case storeUnavailable
    /// 아직 커밋되지 않은 묶음이 있어 저장소 내용이 화면 상태와 다르다.
    case pendingCommands(Int)
}
