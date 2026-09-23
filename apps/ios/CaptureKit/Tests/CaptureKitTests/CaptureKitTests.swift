import CaptureKit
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

    func testRoleIsFixedAtPenDownAndSwitchBlockedWhileWriting() throws {
        let session = CaptureSession()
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
        let session = CaptureSession()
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
        let session = CaptureSession()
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

    private func write(_ session: CaptureSession, _ queue: SaveQueue, _ points: [(CGFloat, CGFloat)]) {
        let pk = pkStroke(points)
        session.beginStroke(cellRect: cell, toolWidth: 6)
        let ctx = session.contextForCommittedStroke(cellRect: cell, toolWidth: 6)
        session.endStroke()
        let cmd = session.commit(context: ctx) { id, order in StrokeConverter.convert(pk, context: ctx, strokeId: id, order: order) }
        queue.enqueue(cmd, nativeOriginal: pk)
    }

    func testWritesGakThenUndoAndRewriteAndSurvivesReopen() throws {
        let session = CaptureSession()
        for _ in 0 ..< 3 { try session.nextSample(force: true) }
        XCTAssertEqual(session.currentSample.character, "각")

        var queue: SaveQueue? = SaveQueue(rootDir: root, projectId: "prototype", projectName: "테스트") { _ in }
        write(session, queue!, [(120, 220), (250, 220), (240, 380)])        // L
        try session.nextRole()
        write(session, queue!, [(360, 210), (360, 420)])                    // V
        write(session, queue!, [(360, 300), (440, 300)])
        try session.nextRole()
        write(session, queue!, [(180, 460), (420, 460), (400, 580)])        // T
        queue!.waitUntilIdle()

        var strokes = try queue!.activeStrokes()
        XCTAssertEqual(strokes.map(\.role), [.l, .v, .v, .t])
        XCTAssertEqual(strokes.map(\.order), [0, 1, 2, 3])
        XCTAssertTrue(strokes.allSatisfy { $0.syllable == 0xAC01 && $0.layout.hasFinal })

        // T 되돌리기, V 다시 쓰기
        if let undo = try session.undoLast() { queue!.enqueue(undo) }
        try session.previousRole()
        queue!.enqueue(try session.rewriteRole().command)
        queue!.waitUntilIdle()
        strokes = try queue!.activeStrokes()
        XCTAssertEqual(strokes.map(\.role), [.l])

        // 다시 열어도 리비전과 획이 이어지고, 네이티브 원본은 고아 정리에서 살아남는다.
        queue = nil
        let files = root.appendingPathComponent("files")
        let originals = try FileManager.default.contentsOfDirectory(atPath: files.path).filter { $0.contains("-native-") }
        XCTAssertEqual(originals.count, 4)

        var status: SaveQueue.Status?
        let exp = expectation(description: "status")
        let reopened = SaveQueue(rootDir: root, projectId: "prototype", projectName: "테스트") {
            if status == nil { status = $0; exp.fulfill() }
        }
        reopened.waitUntilIdle()
        wait(for: [exp], timeout: 5)
        XCTAssertEqual(status?.revision, 6)
        XCTAssertNil(status?.lastError)
        XCTAssertEqual(try reopened.activeStrokes().map(\.role), [.l])
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: files.path).filter { $0.contains("-native-") }.count, 4)
    }
}
