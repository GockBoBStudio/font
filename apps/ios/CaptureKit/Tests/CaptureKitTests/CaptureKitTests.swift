import CaptureKit
import CoreText
import CryptoKit
import PencilKit
import XCTest

private let cell = CGRect(x: 100, y: 200, width: 400, height: 400)

private func pkStroke(_ points: [(CGFloat, CGFloat)], force: CGFloat = 2, transform: CGAffineTransform = .identity) -> PKStroke {
    let pts = points.enumerated().map { i, p in
        PKStrokePoint(
            location: CGPoint(x: p.0, y: p.1), timeOffset: Double(i) * 0.008,
            size: CGSize(width: 6, height: 6), opacity: 1, force: force,
            azimuth: 0.5, altitude: .pi / 3
        )
    }
    let path = PKStrokePath(controlPoints: pts, creationDate: Date())
    return PKStroke(ink: PKInk(.monoline, color: .black), path: path, transform: transform, mask: nil)
}

private func context(_ role: Role = .l) -> StrokeContext {
    let s = SampleSpec.prototype[0]
    return StrokeContext(sampleId: s.sampleId, role: role, syllable: s.syllable, layout: s.layout, cellRect: cell, toolWidth: 6)
}

final class StrokeConverterTests: XCTestCase {
    func testConvertsControlPointsWithTransformAndCellMapping() {
        let stroke = pkStroke([(0, 0), (200, 200), (400, 400)], transform: CGAffineTransform(translationX: 100, y: 200))
        let s = StrokeConverter.convert(stroke, context: context(), strokeId: "id", order: 3)

        XCTAssertEqual(s.samples.count, 3, "보간점 없이 제어점만")
        XCTAssertEqual(s.samples[0].x, 100)
        XCTAssertEqual(s.samples[0].y, 200)
        // PencilKit은 시간·각도를 낮은 정밀도로 저장한다(오차 ~1e-4). 변환 오류와 구분하기 위한 허용치.
        XCTAssertEqual(s.samples[2].tMs, 16, accuracy: 1e-3)
        XCTAssertEqual(s.coordSpace, .canvas)
        XCTAssertEqual(s.inputSource, .pencilKitStrokePath)
        XCTAssertEqual(s.order, 3)
        XCTAssertEqual(s.tool.nominalWidth, 6.0 / 400.0, accuracy: 1e-12)

        // Rust `Affine2D::apply`(윤곽 생성이 쓰는 규약)로 확인한다.
        let first = affineApply(m: s.canvasToCell, x: s.samples[0].x, y: s.samples[0].y)
        let last = affineApply(m: s.canvasToCell, x: s.samples[2].x, y: s.samples[2].y)
        XCTAssertEqual(first.x, 0, accuracy: 1e-12)
        XCTAssertEqual(first.y, 0, accuracy: 1e-12)
        XCTAssertEqual(last.x, 1, accuracy: 1e-12)
        XCTAssertEqual(last.y, 1, accuracy: 1e-12)
        XCTAssertEqual(s.schemaVersion, schemaVersion())
    }

    func testPressureTiltAzimuth() throws {
        let s = StrokeConverter.convert(pkStroke([(10, 10), (20, 20)], force: 100), context: context(), strokeId: "id", order: 0)
        let p = s.samples[0]
        XCTAssertEqual(try XCTUnwrap(p.pressure), 1, "0..1로 제한")
        XCTAssertEqual(try XCTUnwrap(p.tiltRad), Float.pi / 6, accuracy: 1e-3, "tilt = π/2 − altitude")
        XCTAssertEqual(try XCTUnwrap(p.azimuthRad), 0.5, accuracy: 1e-3)
    }

    func testZeroForceBecomesMissingPressure() {
        let s = StrokeConverter.convert(pkStroke([(10, 10), (20, 20)], force: 0), context: context(), strokeId: "id", order: 0)
        XCTAssertTrue(s.samples.allSatisfy { $0.pressure == nil }, "필압 미지원을 0으로 위조하지 않음")
    }

    func testNativeOriginalRoundTrips() throws {
        let stroke = pkStroke([(10, 10), (20, 20), (30, 15)])
        let restored = try PKDrawing(data: StrokeConverter.nativeOriginal(stroke))
        XCTAssertEqual(restored.strokes.count, 1)
        XCTAssertEqual(restored.strokes[0].path.count, 3)
    }
}

final class CaptureSessionTests: XCTestCase {
    func testPrototypeCoversSixLayoutsAndRoles() {
        let samples = SampleSpec.prototype
        XCTAssertEqual(samples.map(\.character).joined(), "가고과각국곽값")
        let layouts = Set(samples.map { "\($0.layout.vowel)-\($0.layout.hasFinal)" })
        XCTAssertEqual(layouts.count, 6)
        XCTAssertEqual(samples[0].roles, [.l, .v])
        XCTAssertEqual(samples[3].roles, [.l, .v, .t])
        XCTAssertEqual(samples[6].jamo[.t], "ㅄ")
        XCTAssertEqual(samples[2].jamo[.v], "ㅘ")
    }

    func testStandardListFollowsRustSampleGroups() {
        let samples = SampleSpec.standard
        XCTAssertEqual(samples.count, 119)
        XCTAssertEqual(Set(samples.map(\.sampleId)).count, 119)
        XCTAssertEqual(samples[0].character, "가")
        let labels = samples.compactMap(\.groupLabel)
        XCTAssertEqual(labels.count, 119)
        XCTAssertEqual(labels.reduce(into: [String]()) { if $0.last != $1 { $0.append($1) } },
                       ["A", "B", "C", "D", "E·보완", "F·보완", "G·보완"])
    }

    func testRoleIsFixedAtPenDownAndSwitchBlockedWhileWriting() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        session.beginStroke(cellRect: cell, toolWidth: 6)
        XCTAssertThrowsError(try session.nextRole(force: true)) {
            XCTAssertEqual($0 as? CaptureSessionError, .strokeInProgress)
        }
        let ctx = session.contextForCommittedStroke(cellRect: cell, toolWidth: 6)
        XCTAssertEqual(ctx.role, .l)
        session.endStroke()
        _ = session.commit(context: ctx) { id, order in StrokeConverter.convert(pkStroke([(1, 1)]), context: ctx, strokeId: id, order: order) }
        try session.nextRole()
        XCTAssertEqual(session.currentRole, .v)
    }

    func testEmptyRoleNeedsConfirmationAndCancelledStrokeIsDropped() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        session.beginStroke(cellRect: cell, toolWidth: 6)
        session.endStroke() // 취소: drawing에 추가되지 않음
        XCTAssertThrowsError(try session.nextRole()) { XCTAssertEqual($0 as? CaptureSessionError, .roleEmpty(.l)) }
        try session.nextRole(force: true)
        XCTAssertThrowsError(try session.nextRole(force: true)) { XCTAssertEqual($0 as? CaptureSessionError, .noMoreRoles) }
        XCTAssertThrowsError(try session.nextSample()) { XCTAssertEqual($0 as? CaptureSessionError, .roleEmpty(.l)) }
        try session.nextSample(force: true)
        XCTAssertEqual(session.currentSample.character, "고")
        XCTAssertEqual(session.currentRole, .l)
    }

    func testUndoTargetsLastStrokeOfCurrentRoleOnly() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        var ids: [String] = []
        func write() {
            let ctx = session.contextForCommittedStroke(cellRect: cell, toolWidth: 6)
            let cmd = session.commit(context: ctx) { id, order in
                StrokeConverter.convert(pkStroke([(1, 1)]), context: ctx, strokeId: id, order: order)
            }
            if case let .commitStroke(stroke) = cmd { ids.append(stroke.strokeId) }
        }
        write()
        try session.nextRole()
        write()
        write()
        XCTAssertEqual(try session.undoLast(), .undoStroke(strokeId: ids[2]))
        XCTAssertEqual(try session.undoLast(), .undoStroke(strokeId: ids[1]))
        XCTAssertNil(try session.undoLast(), "다른 역할(L) 획은 되돌리지 않음")
        XCTAssertEqual(session.strokeIds(for: .l), [ids[0]])
    }

    func testRoleGuideStaysInsideCell() {
        let unit = CGRect(x: 0, y: 0, width: 1, height: 1)
        for s in SampleSpec.prototype {
            for r in s.roles {
                XCTAssertTrue(unit.contains(RoleGuide.region(role: r, layout: s.layout)), "\(s.character) \(r)")
            }
        }
    }
}

/// 실제 Rust 저장소까지 통과하는 통합 테스트.
final class SaveQueueIntegrationTests: XCTestCase {
    private var root: URL!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory.appendingPathComponent("capturekit-\(UUID().uuidString)")
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: root)
    }

    private func queue(retryInterval: TimeInterval = 1, openStore: ((String) throws -> StoreHandle)? = nil) -> SaveQueue {
        if let openStore {
            return SaveQueue(
                rootDir: root, projectId: "prototype", projectName: "테스트", retryInterval: retryInterval, openStore: openStore
            )
        }
        return SaveQueue(rootDir: root, projectId: "prototype", projectName: "테스트")
    }

    /// 큐 작업을 모두 끝낸 뒤 메인 스레드로 전달된 마지막 상태.
    private func settledStatus(_ queue: SaveQueue) -> SaveQueue.Status? {
        var latest: SaveQueue.Status?
        queue.onStatus = { latest = $0 }
        queue.waitUntilIdle()
        let exp = expectation(description: "main")
        DispatchQueue.main.async { exp.fulfill() }
        wait(for: [exp], timeout: 5)
        return latest
    }

    private func waitFor<T>(_ start: (@escaping (Result<T, Error>) -> Void) -> Void) throws -> T {
        var result: Result<T, Error>?
        let exp = expectation(description: "load")
        start { result = $0; exp.fulfill() }
        wait(for: [exp], timeout: 5)
        return try XCTUnwrap(result).get()
    }

    private func active(_ queue: SaveQueue) throws -> [Stroke] {
        try waitFor { queue.loadResumeState(completion: $0) }.active
    }

    private func sample(_ queue: SaveQueue, _ sampleId: String) throws -> [SavedStroke] {
        try waitFor { queue.loadSample(sampleId, transform: { $0 }, completion: $0) }
    }

    private func write(_ session: CaptureSession, _ queue: SaveQueue, _ points: [(CGFloat, CGFloat)]) {
        let pk = pkStroke(points)
        session.beginStroke(cellRect: cell, toolWidth: 6)
        let ctx = session.contextForCommittedStroke(cellRect: cell, toolWidth: 6)
        session.endStroke()
        let cmd = session.commit(context: ctx) { id, order in StrokeConverter.convert(pk, context: ctx, strokeId: id, order: order) }
        queue.enqueue(cmd, nativeOriginal: pk)
    }

    func testWritesGakThenUndoAndRewriteAndSurvivesReopen() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        for _ in 0 ..< 3 { try session.nextSample(force: true) }
        XCTAssertEqual(session.currentSample.character, "각")

        var queue: SaveQueue? = self.queue()
        write(session, queue!, [(120, 220), (250, 220), (240, 380)])        // L
        try session.nextRole()
        write(session, queue!, [(360, 210), (360, 420)])                    // V
        write(session, queue!, [(360, 300), (440, 300)])
        try session.nextRole()
        write(session, queue!, [(180, 460), (420, 460), (400, 580)])        // T
        queue!.waitUntilIdle()

        var strokes = try active(queue!)
        XCTAssertEqual(strokes.map(\.role), [.l, .v, .v, .t])
        XCTAssertEqual(strokes.map(\.order), [0, 1, 2, 3])
        XCTAssertTrue(strokes.allSatisfy { $0.syllable == 0xAC01 && $0.layout.hasFinal })

        // T 되돌리기, V 다시 쓰기
        if let undo = try session.undoLast() { queue!.enqueue(undo) }
        try session.previousRole()
        queue!.enqueue(try session.rewriteRole().command)
        queue!.waitUntilIdle()
        strokes = try active(queue!)
        XCTAssertEqual(strokes.map(\.role), [.l])

        // 다시 열어도 리비전과 획이 이어지고, 네이티브 원본은 고아 정리에서 살아남는다.
        queue = nil
        let files = root.appendingPathComponent("files")
        let originals = try FileManager.default.contentsOfDirectory(atPath: files.path).filter { $0.contains("-native-") }
        XCTAssertEqual(originals.count, 4)

        let reopened = self.queue()
        let status = settledStatus(reopened)
        XCTAssertEqual(status?.revision, 6)
        XCTAssertNil(status?.lastError)
        XCTAssertEqual(try active(reopened).map(\.role), [.l])
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: files.path).filter { $0.contains("-native-") }.count, 4)
    }

    /// PencilKit에서 변환한 캔버스 좌표 획으로 Rust 생성 경로가 검증된 TTF를 게시한다.
    func testGeneratesFontFromCapturedStrokes() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        for _ in 0 ..< 3 { try session.nextSample(force: true) }
        let queue = self.queue()
        write(session, queue, [(120, 220), (250, 220), (240, 380)])      // L
        try session.nextRole()
        write(session, queue, [(360, 210), (360, 420)])                  // V
        try session.nextRole()
        write(session, queue, [(180, 460), (420, 460), (400, 580)])      // T

        // 대기 명령을 먼저 커밋하므로 저장이 끝나기를 따로 기다리지 않는다.
        let font = try waitFor { queue.generate(family: "테스트", completion: $0) }
        XCTAssertEqual(font.revision, 3)
        XCTAssertEqual(font.report.mapped, "각")
        XCTAssertTrue(font.report.writtenUnmapped.isEmpty)
        XCTAssertNotNil(CTFontManagerCreateFontDescriptorFromData(font.data as CFData))
    }

    func testGenerateWithoutWritingIsNothingToGenerate() {
        let queue = self.queue()
        XCTAssertThrowsError(try waitFor { queue.generate(family: "테스트", completion: $0) }) {
            guard case BridgeError.NothingToGenerate = $0 else { return XCTFail("\($0)") }
        }
    }

    func testGenerateFailsWhenStoreCannotOpen() {
        let queue = self.queue(openStore: { _ in throw BridgeError.Store(detail: "locked") })
        XCTAssertThrowsError(try waitFor { queue.generate(family: "테스트", completion: $0) }) {
            XCTAssertEqual($0 as? SaveQueueError, .storeUnavailable)
        }
    }

    /// 리뷰 #2: 다시 연 세션이 이전 획과 순서 번호를 겹치지 않고, 첫 미완료 표본·역할에서 이어진다.
    func testRestoredSessionContinuesWithoutOrderCollision() throws {
        let queue = self.queue()
        let first = CaptureSession(samples: SampleSpec.prototype)
        write(first, queue, [(120, 220), (250, 380)])   // 가 L
        try first.nextRole()
        write(first, queue, [(360, 210), (360, 420)])   // 가 V
        try first.nextSample()
        write(first, queue, [(150, 220), (400, 220)])   // 고 L

        let second = CaptureSession(samples: SampleSpec.prototype)
        second.restore(from: try waitFor { queue.loadResumeState(completion: $0) })
        XCTAssertEqual(second.currentSample.character, "고")
        XCTAssertEqual(second.currentRole, .v)
        XCTAssertEqual(second.strokeIds(for: .l).count, 1)
        write(second, queue, [(250, 300), (250, 420)])  // 고 V

        let strokes = try active(queue)
        let goOrders = strokes.filter { $0.syllable == 0xACE0 }.map(\.order)
        XCTAssertEqual(goOrders, [0, 1], "순서 번호가 이어진다")
        XCTAssertEqual(Set(strokes.map(\.strokeId)).count, strokes.count)
    }

    /// 실행 취소한 획의 순서 번호는 다시 연 세션에서도 다시 쓰이지 않는다.
    func testRestoredOrderSkipsUndoneStrokes() throws {
        let queue = self.queue()
        let first = CaptureSession(samples: SampleSpec.prototype)
        for _ in 0 ..< 3 { write(first, queue, [(120, 220), (250, 380)]) }
        for _ in 0 ..< 2 { queue.enqueue(try XCTUnwrap(try first.undoLast())) }

        let second = CaptureSession(samples: SampleSpec.prototype)
        second.restore(from: try waitFor { queue.loadResumeState(completion: $0) })
        write(second, queue, [(120, 220), (250, 380)])
        XCTAssertEqual(try active(queue).map(\.order), [0, 3])
    }

    /// 리뷰 #1: 원본 첨부 실패가 성공한 커밋에 가려지지 않고, 다시 시도하면 첨부된다.
    func testOriginalAttachFailureIsKeptAndRetried() throws {
        let queue = self.queue()
        let files = root.appendingPathComponent("files")
        _ = settledStatus(queue)
        try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: files.path)
        defer { try? FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: files.path) }

        let session = CaptureSession(samples: SampleSpec.prototype)
        write(session, queue, [(120, 220), (250, 380)])
        write(session, queue, [(130, 230), (260, 390)])
        var status = settledStatus(queue)
        XCTAssertNotNil(status?.lastError)
        XCTAssertEqual(status?.pending, 2, "첨부 재시도만 남는다")
        XCTAssertEqual(status?.backlogged, false, "첨부 대기는 입력을 막지 않는다")
        XCTAssertEqual(status?.revision, 2, "첨부 실패가 이후 획 커밋을 막지 않는다")
        let sampleId = SampleSpec.prototype[0].sampleId
        let saved = try sample(queue, sampleId)
        XCTAssertEqual(saved.count, 2, "공통 획은 모두 커밋됐다")
        XCTAssertTrue(saved.allSatisfy { $0.nativeOriginal == nil })

        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: files.path)
        queue.flush()
        status = settledStatus(queue)
        XCTAssertNil(status?.lastError)
        XCTAssertEqual(status?.pending, 0)
        XCTAssertTrue(try sample(queue, sampleId).allSatisfy { $0.nativeOriginal != nil })
    }

    /// 커밋되지 않은 명령이 남아 있으면 읽기는 실패한다. 빠진 획으로 화면을 그리지 않게 한다.
    func testReadFailsWhileCommandsArePending() throws {
        let queue = self.queue()
        queue.enqueue(.undoStroke(strokeId: "missing"))
        XCTAssertThrowsError(try sample(queue, SampleSpec.prototype[0].sampleId)) {
            XCTAssertEqual($0 as? SaveQueueError, .pendingCommands(1))
        }
        XCTAssertEqual(settledStatus(queue)?.pending, 1)
    }

    /// 리뷰 #3: 저장소 열기에 실패해도 다음 시도에서 다시 열고 대기 작업을 저장한다.
    func testStoreOpenIsRetried() throws {
        var attempts = 0
        let queue = self.queue(openStore: { path in
            attempts += 1
            if attempts == 1 { throw BridgeError.Store(detail: "locked") }
            return try StoreHandle.open(rootDir: path)
        })
        XCTAssertNotNil(settledStatus(queue)?.lastError)
        write(CaptureSession(samples: SampleSpec.prototype), queue, [(120, 220), (250, 380)])
        let status = settledStatus(queue)
        XCTAssertNil(status?.lastError)
        XCTAssertEqual(status?.revision, 1)
        XCTAssertEqual(attempts, 2)
    }

    /// 한도를 넘겨도 획은 버리지 않고, 저장소가 돌아오면 `enqueue`·`flush` 없이 스스로 비워 막힘이 풀린다.
    func testBacklogBlocksThenDrainsByItself() throws {
        let failing = LockedFlag(true)
        let queue = self.queue(retryInterval: 0.05, openStore: { path in
            if failing.value { throw BridgeError.Store(detail: "full") }
            return try StoreHandle.open(rootDir: path)
        })
        let session = CaptureSession(samples: SampleSpec.prototype)
        let count = SaveQueue.maxPendingCommands + 1
        for i in 0 ..< count - 1 { write(session, queue, [(120, 220 + CGFloat(i)), (250, 380)]) }
        XCTAssertEqual(settledStatus(queue)?.backlogged, true)
        write(session, queue, [(130, 230), (260, 390)])
        var status = settledStatus(queue)
        XCTAssertEqual(status?.pending, count, "한도를 넘긴 획도 받는다")
        XCTAssertEqual(status?.revision, 0)

        failing.value = false
        let deadline = Date().addingTimeInterval(5)
        repeat {
            Thread.sleep(forTimeInterval: 0.05)
            status = settledStatus(queue)
        } while status?.pending != 0 && Date() < deadline
        XCTAssertEqual(status?.backlogged, false)
        XCTAssertNil(status?.lastError)
        XCTAssertEqual(status?.revision, UInt64(count))
        XCTAssertEqual(try active(queue).map(\.order), (0 ..< UInt32(count)).map { $0 })
    }
}

/// 저장 큐 스레드와 테스트 스레드가 함께 읽고 쓰는 값.
private final class LockedFlag: @unchecked Sendable {
    private let lock = NSLock()
    private var stored: Bool
    init(_ value: Bool) { stored = value }
    var value: Bool {
        get { lock.withLock { stored } }
        set { lock.withLock { stored = newValue } }
    }
}

final class StrokeRestorerTests: XCTestCase {
    private let currentCell = CGRect(x: 40, y: 60, width: 200, height: 200)

    private func normalized(_ s: Stroke) -> [CGPoint] {
        s.samples.map { p in
            let q = affineApply(m: s.canvasToCell, x: p.x, y: p.y)
            return CGPoint(x: q.x, y: q.y)
        }
    }

    private func assertSamePoints(_ a: [CGPoint], _ b: [CGPoint], file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertEqual(a.count, b.count, file: file, line: line)
        for (p, q) in zip(a, b) {
            XCTAssertEqual(p.x, q.x, accuracy: 1e-3, file: file, line: line)
            XCTAssertEqual(p.y, q.y, accuracy: 1e-3, file: file, line: line)
        }
    }

    private func saved(original: Bool) -> SavedStroke {
        let pk = pkStroke([(120, 220), (300, 400), (480, 580)])
        let stroke = StrokeConverter.convert(pk, context: context(), strokeId: "id", order: 0)
        return SavedStroke(stroke: stroke, nativeOriginal: original ? StrokeConverter.nativeOriginal(pk) : nil)
    }

    /// 원본·공통 획 어느 쪽으로 복구해도 다른 크기의 칸에서 칸 기준 위치가 유지된다.
    private func assertRestoreKeepsCellPosition(original: Bool) throws {
        let s = saved(original: original)
        let restored = try XCTUnwrap(StrokeRestorer.restore(s, into: currentCell, ink: PKInk(.monoline, color: .black)))
        let again = StrokeConverter.convert(
            restored,
            context: StrokeContext(sampleId: "x", role: .l, syllable: 0xAC00, layout: s.stroke.layout, cellRect: currentCell, toolWidth: 3),
            strokeId: "id2", order: 0
        )
        assertSamePoints(normalized(again), normalized(s.stroke))
    }

    func testRestoreFromCommonStrokeKeepsCellPosition() throws {
        try assertRestoreKeepsCellPosition(original: false)
    }

    func testRestoreFromNativeOriginalKeepsCellPosition() throws {
        try assertRestoreKeepsCellPosition(original: true)
    }
}

/// 교차 플랫폼 기준 저장소(`fixtures/store/`, Rust `make_store_fixture` 예제가 생성). Rust·Android 테스트와 같은 파일을 열어
/// 같은 기대값(`expected.json`)과 비교한다.
final class StoreFixtureTests: XCTestCase {
    private static let projectId = "fixture-project"
    private static let sampleId = "sample-AC00"
    private let fixtures = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().appendingPathComponent("../../../../../fixtures/store").standardizedFileURL
    private var root: URL!
    private var store: StoreHandle!

    override func setUpWithError() throws {
        // 잠금·생성 결과로 기준 파일이 바뀌지 않게 복사본을 연다.
        root = FileManager.default.temporaryDirectory.appendingPathComponent("store-fixture-\(UUID().uuidString)")
        try FileManager.default.copyItem(at: fixtures.appendingPathComponent("project"), to: root)
        store = try StoreHandle.open(rootDir: root.path)
    }

    override func tearDownWithError() throws {
        store = nil
        try? FileManager.default.removeItem(at: root)
    }

    func testOpensWithExpectedState() throws {
        let data = try Data(contentsOf: fixtures.appendingPathComponent("expected.json"))
        let expected = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        let resume = try store.resumeState(projectId: Self.projectId)
        XCTAssertEqual(expected["revision"] as? UInt64, try store.revision(projectId: Self.projectId))
        XCTAssertEqual(expected["active_stroke_ids"] as? [String], resume.active.map(\.strokeId))
        XCTAssertEqual(
            expected["next_order"] as? [String: UInt32],
            Dictionary(uniqueKeysWithValues: resume.nextOrder.map { ($0.sampleId, $0.next) })
        )

        let sample = try store.sampleStrokes(projectId: Self.projectId, sampleId: Self.sampleId)
        let rows = try XCTUnwrap(expected["sample_strokes"] as? [[String: Any]])
        XCTAssertEqual(rows.map { $0["stroke_id"] as? String }, sample.map(\.stroke.strokeId))
        XCTAssertEqual(rows.map { $0["input_source"] as? String }, sample.map { Self.sourceName($0.stroke.inputSource) })
        XCTAssertEqual(rows.map { $0["native_original"] as? String }, sample.map { $0.nativeOriginal.map { String(decoding: $0, as: UTF8.self) } })

        let generated = try store.generate(projectId: Self.projectId, family: "기준")
        XCTAssertEqual(expected["mapped"] as? String, generated.report.mapped)
        XCTAssertEqual(expected["missing_slot_count"] as? UInt32, generated.report.missingSlotCount)
        XCTAssertEqual(expected["ttf_sha256"] as? String, SHA256.hash(data: generated.ttf).map { String(format: "%02x", $0) }.joined())
    }

    /// 다른 플랫폼 원본은 `PKDrawing` 디코더에 넘기지 않고 공통 획으로 복원한다.
    func testOnlyPencilKitOriginalsGoToDecoder() throws {
        let originals = try store.sampleStrokes(projectId: Self.projectId, sampleId: Self.sampleId)
            .map { StrokeRestorer.nativeOriginal($0).map { String(decoding: $0, as: UTF8.self) } }
        XCTAssertEqual(originals, [nil, "pencil-kit-original", nil])
    }

    private static func sourceName(_ source: InputSource) -> String {
        switch source {
        case .pencilKitStrokePath: "pencil_kit_stroke_path"
        case .androidInk: "android_ink"
        case .androidMotionEvent: "android_motion_event"
        case .synthetic: "synthetic"
        }
    }
}
