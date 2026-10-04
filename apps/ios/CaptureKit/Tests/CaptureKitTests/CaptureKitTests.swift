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

/// 칸 [0,1]² 좌표를 `cell` 기준 캔버스 좌표로.
private func at(_ x: CGFloat, _ y: CGFloat) -> (CGFloat, CGFloat) { (cell.minX + x * cell.width, cell.minY + y * cell.height) }

/// '가'를 필순대로: ㄱ, ㅏ 세로획, ㅏ 곁획. Android `Fixtures.kt`와 같다.
private let ga = [
    [at(0.1, 0.2), at(0.45, 0.2), at(0.4, 0.8)],
    [at(0.75, 0.05), at(0.75, 0.95)],
    [at(0.75, 0.5), at(0.9, 0.5)],
]

/// '값'(초성 구역 x < 0.62, y < 0.578)을 받침 전까지: ㄱ, 초·중성 경계 바로 왼쪽의 세로획, ㅏ 세로획, ㅏ 곁획.
/// 둘째 획은 초성 구역 안이지만 초성 획수(ㄱ 1획)를 넘으므로 처음엔 중성이다. ㅏ 두 획이 오면 ㅏ가 2획이라 초성으로 바뀐다.
private let gan = [
    [at(0.1, 0.1), at(0.45, 0.1), at(0.4, 0.5)],
    [at(0.6, 0.1), at(0.6, 0.5)],
    [at(0.75, 0.05), at(0.75, 0.55)],
    [at(0.75, 0.3), at(0.9, 0.3)],
]

extension CaptureSession {
    /// 펜 다운 → 확정까지 한 획. `drawingDidChange`에서 하는 변환과 같다.
    @discardableResult
    fileprivate func commitStroke(_ points: [(CGFloat, CGFloat)]) -> Committed { commitStroke(pkStroke(points)) }

    fileprivate func commitStroke(_ pk: PKStroke) -> Committed {
        beginStroke(cellRect: cell, toolWidth: 6)
        endStroke()
        let ctx = contextForCommittedStroke(pk, cellRect: cell, toolWidth: 6).context
        return commit(context: ctx) { id, order in StrokeConverter.convert(pk, context: ctx, strokeId: id, order: order) }
    }

    /// 한 획을 쓰고 저장할 획만 돌려준다.
    @discardableResult
    fileprivate func write(_ points: [(CGFloat, CGFloat)]) -> Stroke { commitStroke(points).stroke }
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
        XCTAssertEqual(samples.count, 236)
        XCTAssertEqual(Set(samples.map(\.sampleId)).count, 236)
        XCTAssertEqual(samples[0].character, "가")
        let labels = samples.compactMap(\.groupLabel)
        XCTAssertEqual(labels.count, 236)
        // 초성 모음 묶음 6개 × 받침 유무 12칸(A–L) 뒤에 세로 배치 받침 보완(M).
        XCTAssertEqual(labels.reduce(into: [String]()) { if $0.last != $1 { $0.append($1) } },
                       ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M·보완"])
    }

    func testEditsBlockedWhileWriting() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        session.write(ga[0])
        session.beginStroke(cellRect: cell, toolWidth: 6)
        XCTAssertTrue(session.isStrokeActive)
        XCTAssertFalse(session.isSettled)
        func assertBlocked(_ body: () throws -> Void, line: UInt = #line) {
            XCTAssertThrowsError(try body(), line: line) { XCTAssertEqual($0 as? CaptureSessionError, .strokeInProgress) }
        }
        assertBlocked { _ = try session.undoLast() }
        assertBlocked { _ = try session.rewriteSample() }
        assertBlocked { _ = try session.setBoundaries(first: 1, second: 1) }
        assertBlocked { _ = try session.completeSample() }
        assertBlocked { try session.nextSample(force: true) }
        session.cancelStroke() // 취소: drawing에 추가되지 않고, 큐에도 안 남는다
        XCTAssertFalse(session.isStrokeActive)
        XCTAssertTrue(session.isSettled)
        XCTAssertEqual(session.currentStrokeIds.count, 1)
    }

    /// 큐가 실제로 비는 시점을 콜백이 아니라 `isSettled`를 직접 읽어서 확인한다. 한때 `onSettle` 콜백을
    /// 뒀는데, `contextForCommittedStroke`가 `canvasViewDrawingDidChange`의 반복문 한가운데서 큐를 비우는
    /// 순간 그 콜백이 곧장 `showRoles()`를 불러 `canvas.drawing`을 건드렸다. 그 시점엔 아직 `drawn`이
    /// 방금 확정된 획을 못 따라잡은 상태라(반복문이 끝나기 전) `drawn`과 실제 캔버스 획 수가 어긋났고,
    /// 다시 대입이 스스로를 다시 부르는 재진입까지 겹쳐 막 쓰던 획이 사라졌다(실기기 재현·로그로 확인).
    /// 그래서 지금은 콜백 없이, "안전한 지점"(반복문이 다 끝난 뒤, 또는 타이머)에서만 상태를 확인한다.
    func testQueueDrainsByCommit() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        session.beginStroke(cellRect: cell, toolWidth: 6)
        session.endStroke()
        XCTAssertFalse(session.isSettled, "아직 확정 전")
        let pk = pkStroke(ga[0])
        let result = session.contextForCommittedStroke(pk, cellRect: cell, toolWidth: 6)
        XCTAssertTrue(session.isSettled, "이 호출로 큐가 빈다")
        _ = session.commit(context: result.context) { id, order in StrokeConverter.convert(pk, context: result.context, strokeId: id, order: order) }
        XCTAssertTrue(session.isSettled)
    }

    /// 시간 초과로 버려도(정상 확정이 아니어도) 큐는 정착된다 — 컨트롤러는 타이머로 `pruneStale`을 불러
    /// 이걸 확인하고 그때 편집 버튼을 다시 켠다. 시계를 주입해 `Thread.sleep` 없이 시간 초과를 만든다.
    func testQueueDrainsByTimeout() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        session.beginStroke(cellRect: cell, toolWidth: 6)
        session.endStroke()
        let dropped = session.pruneStale(now: Date().addingTimeInterval(2))
        XCTAssertEqual(dropped.count, 1)
        XCTAssertTrue(session.isSettled)
    }

    /// 그리는 데 오래 걸린(1.5초) 정상 획은, 아직 펜이 눌려 있는 동안은 시간 초과로 버려지면 안 된다.
    /// 시간 초과는 뗀 시각부터 재야 한다 — 시작 시각부터 재면 이 획이 다 그리기도 전에 사라진다.
    func testSlowStrokeIsNotDroppedWhileStillBeingDrawn() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        session.beginStroke(cellRect: cell, toolWidth: 6)
        // 아직 펜을 안 뗐다(1.5초를 그리는 중). 시간이 아무리 지나도 안 버려져야 한다.
        let dropped = session.pruneStale(now: Date().addingTimeInterval(1.5))
        XCTAssertTrue(dropped.isEmpty)
        XCTAssertTrue(session.isStrokeActive)
    }

    /// 펜을 뗀 직후에도 확정 전 획은 정착되지 않은 것으로 본다.
    /// `didEndUsingTool`이 뜬 시점과 `drawingDidChange`가 그 획을 반영하는 시점 사이(실기기 관측 ~100ms)에
    /// 편집·캔버스 교체가 끼어들면 안 되기 때문이다.
    func testLiftedStrokeIsNotSettledUntilCommitted() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        session.beginStroke(cellRect: cell, toolWidth: 6)
        session.endStroke()
        XCTAssertFalse(session.isStrokeActive, "펜은 뗐다")
        XCTAssertFalse(session.isSettled, "그러나 아직 확정 전이다")
        XCTAssertThrowsError(try session.undoLast()) { XCTAssertEqual($0 as? CaptureSessionError, .strokeInProgress) }
        // 이 획(아직 큐에 남은 바로 그 획)의 확정이 이제 온다. 새 beginStroke를 또 하지 않는다 —
        // 그러면 다른 획이 대기열에 하나 더 생겨 이 테스트의 취지(같은 획의 확정을 기다림)가 어긋난다.
        let pk = pkStroke(ga[0])
        let result = session.contextForCommittedStroke(pk, cellRect: cell, toolWidth: 6)
        _ = session.commit(context: result.context) { id, order in StrokeConverter.convert(pk, context: result.context, strokeId: id, order: order) }
        XCTAssertTrue(session.isSettled, "확정되면 정착된다")
    }

    /// 다음 획이 이미 시작된 뒤에 이전 획이 확정돼도(실기기에서 매 획 벌어지는 일) 자기 자신의 펜 다운
    /// 문맥을 받는다 — 단일 슬롯(`pendingContext`)이던 시절엔 이때 다음 획의 문맥을 잘못 갖다 썼다.
    /// 칸을 서로 다르게 둬서 어느 쪽 문맥을 받았는지 구분한다.
    func testCommitArrivingAfterNextStrokeBeginsGetsItsOwnContext() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        let cell1 = CGRect(x: 0, y: 0, width: 400, height: 400)
        let cell2 = CGRect(x: 500, y: 0, width: 400, height: 400)
        session.beginStroke(cellRect: cell1, toolWidth: 6) // 획 1 다운
        session.endStroke() // 획 1 뗌, 확정 대기
        session.beginStroke(cellRect: cell2, toolWidth: 6) // 획 2가 이미 시작됨(확정보다 빠름)
        XCTAssertTrue(session.isStrokeActive)
        // 획 1의 확정이 이제 도착한다. 큐 앞(획 1의 cell1)을 받아야지, 지금 펜 다운 중인 획 2(cell2)를 받으면 안 된다.
        let pk1 = pkStroke(ga[0])
        let ctx1 = session.contextForCommittedStroke(pk1, cellRect: cell1, toolWidth: 6)
        XCTAssertEqual(ctx1.context.cellRect, cell1, "획 2의 칸이 아니라 자기 자신(획 1)의 칸을 받는다")
        XCTAssertEqual(ctx1.inkRole, .l, "획 1 펜 다운 시점의 도구 색")
        XCTAssertTrue(session.isStrokeActive, "획 2는 여전히 펜이 닿아 있다")
        // 칸이 서로 다른 걸 확인하는 게 목적이라 실제 획 좌표와 안 맞는 칸으로 커밋하면 역할 나누기 결과가
        // 의미 없어진다. 큐 매칭만 확인하고, 역할 나누기 자체는 다른 테스트(`testStrokesWrittenInOneGoAreSplitAsTheyCome`)가 본다.
        session.endStroke() // 획 2도 뗀다
        let pk2 = pkStroke(ga[1])
        let ctx2 = session.contextForCommittedStroke(pk2, cellRect: cell2, toolWidth: 6)
        XCTAssertEqual(ctx2.context.cellRect, cell2, "이번엔 획 2 자기 자신의 칸")
        XCTAssertTrue(session.isSettled)
    }

    /// 짧은 탭 등으로 PencilKit이 아예 획을 만들지 않아 확정이 끝내 안 오면(유령 항목), 허용 시간을 넘긴
    /// 뒤 도착한 새 획은 유령의 문맥이 아니라 자기 자신의 문맥을 받고, 큐도 정착된다. 이게 없으면 되돌리기·
    /// 다음 글자가 영원히 막히고, 다음 획이 유령의 칸·역할을 잘못 물려받는다.
    func testStaleUnconfirmedStrokeIsDroppedForANewerCommit() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        let ghostCell = CGRect(x: 0, y: 0, width: 1, height: 1)
        session.beginStroke(cellRect: ghostCell, toolWidth: 6) // 유령 획: 확정이 끝내 안 온다
        session.endStroke()
        XCTAssertFalse(session.isSettled)
        Thread.sleep(forTimeInterval: 1.1) // 허용 시간(1s) 초과
        session.beginStroke(cellRect: cell, toolWidth: 6) // 진짜 획: 방금 시작
        session.endStroke()
        let pk = pkStroke(ga[0]) // creationDate가 방금 시작한 획과 가깝다
        let ctx = session.contextForCommittedStroke(pk, cellRect: cell, toolWidth: 6)
        XCTAssertEqual(ctx.context.cellRect, cell, "유령 획의 칸이 아니라 자기 자신의 칸을 받는다")
        XCTAssertTrue(session.isSettled)
    }

    /// 순서(펜 다운 순서 = 확정 순서)만 믿지 않는다 — 코드 리뷰 지적. 아직 시간 초과 전이라 큐 앞을 막고
    /// 있는 유령이 있어도, 확정된 `pk`의 생성 시각에 더 가까운 항목을 고른다.
    func testNearestMatchSkipsAnUnstalePhantomAheadInQueue() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        let phantomCell = CGRect(x: 0, y: 0, width: 1, height: 1)
        session.beginStroke(cellRect: phantomCell, toolWidth: 6) // 유령: 아직 시간 초과(1s) 전
        session.endStroke()
        Thread.sleep(forTimeInterval: 0.05)
        session.beginStroke(cellRect: cell, toolWidth: 6) // 진짜 획: 훨씬 최근에 시작
        session.endStroke()
        let pk = pkStroke(ga[0]) // creationDate가 진짜 획과 가깝다
        let result = session.contextForCommittedStroke(pk, cellRect: cell, toolWidth: 6)
        XCTAssertEqual(result.context.cellRect, cell, "순서상 앞선 유령이 아니라 생성 시각이 가까운 획을 받는다")
        XCTAssertFalse(session.isSettled, "유령은 아직 시간 초과 전이라 큐에 남아 있다")
    }

    func testStrokesWrittenInOneGoAreSplitAsTheyCome() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        let committed = ga.map { session.commitStroke($0) }
        XCTAssertEqual(committed.map(\.stroke.role), [.l, .v, .v])
        XCTAssertTrue(committed.allSatisfy { $0.reassign == nil }, "쓰는 중 앞 획 역할이 바뀌지 않음")
        XCTAssertEqual(session.currentRoles, [.l, .v, .v])
        XCTAssertEqual(session.currentStrokeIds, committed.map(\.stroke.strokeId))
        XCTAssertEqual(session.provisionalRole, .v, "다음 펜 다운의 임시 역할은 직전 획의 역할")
        XCTAssertNil(try session.completeSample(), "모든 역할에 획이 있어 마칠 때 바뀌지 않음")
    }

    func testLaterStrokesCanReassignEarlierOnes() throws {
        let session = CaptureSession(samples: [try XCTUnwrap(SampleSpec(character: "값"))])
        let committed = gan.map { session.commitStroke($0) }
        XCTAssertEqual(committed.map(\.stroke.role), [.l, .v, .v, .v])
        XCTAssertEqual(committed.prefix(3).map(\.reassign), [nil, nil, nil])
        let second = committed[1].stroke.strokeId
        XCTAssertEqual(committed[3].reassign, .assignRoles(sampleId: "sample-AC12", assignments: [RoleAssignment(strokeId: second, role: .l)]))
        XCTAssertEqual(session.currentRoles, [.l, .l, .v, .v])
        XCTAssertEqual(committed[3].commands, [.commitStroke(stroke: committed[3].stroke), try XCTUnwrap(committed[3].reassign)])
    }

    func testCompletingFillsEmptyRolesAndAsksOnce() throws {
        let session = CaptureSession(samples: ["값", "가"].compactMap { SampleSpec(character: $0) })
        gan.forEach { session.write($0) }
        XCTAssertFalse(session.needsCheck, "쓰는 중에는 여백을 보지 않는다")
        let review = try session.completeSample()
        XCTAssertNotNil(review?.reassign, "받침이 비어 다시 나누고 확인을 요청한다")
        XCTAssertEqual(session.currentRoles.last, .t)
        XCTAssertNil(try session.completeSample(), "같은 획으로 다시 마치면 넘어간다")
        try session.nextSample()
        XCTAssertEqual(session.currentSample.character, "가")
    }

    func testPreviousSampleKeepsWrittenStrokes() throws {
        let session = CaptureSession(samples: ["값", "가"].compactMap { SampleSpec(character: $0) })
        XCTAssertThrowsError(try session.previousSample()) { XCTAssertEqual($0 as? CaptureSessionError, .noMoreSamples) }
        gan.forEach { session.write($0) }
        _ = try session.completeSample()
        let roles = session.currentRoles
        try session.nextSample()
        try session.previousSample()
        XCTAssertEqual(session.currentSample.character, "값")
        XCTAssertEqual(session.currentRoles, roles)
        XCTAssertFalse(try session.undoLast().isEmpty, "돌아온 글자도 되돌릴 수 있다")
    }

    func testAmbiguousSplitAsksOnceWithoutReassigning() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        // 둘째 세로획이 초성 구역 안(x 0.5)이지만 중성 구역과 0.11 떨어져, 획수 비용과 거의 비긴다(여백 0.013).
        session.write(ga[0])
        session.write([at(0.5, 0.1), at(0.5, 0.9)])
        session.write([at(0.75, 0.05), at(0.75, 0.95)])
        XCTAssertEqual(session.currentRoles, [.l, .l, .v])
        XCTAssertFalse(session.needsCheck)
        let review = try XCTUnwrap(try session.completeSample(), "애매하면 확인을 요청한다")
        XCTAssertNil(review.reassign)
        XCTAssertTrue(session.needsCheck)
        XCTAssertNil(try session.completeSample(), "한 번 더 누르면 넘어간다")
        // 획이 바뀌면 다시 확인한다.
        _ = try session.undoLast()
        session.write([at(0.75, 0.05), at(0.75, 0.95)])
        XCTAssertNotNil(try session.completeSample())
    }

    func testGrabOnlyNearHandles() {
        // 받침 있는 4획, 경계 1·3. 반 칸 안에서만 잡는다.
        XCTAssertEqual(grabHandle(x: 1.2, reach: 0.5, first: 1, second: 3, hasFinal: true), 1)
        XCTAssertEqual(grabHandle(x: 2.6, reach: 0.5, first: 1, second: 3, hasFinal: true), 2)
        XCTAssertEqual(grabHandle(x: 0.4, reach: 0.3, first: 1, second: 3, hasFinal: true), 0, "칸 가운데는 어느 손잡이에서도 멀다")
        XCTAssertEqual(grabHandle(x: 3.8, reach: 3.0, first: 1, second: 4, hasFinal: false), 1, "받침 없는 음절은 앞 손잡이뿐")
        XCTAssertEqual(grabHandle(x: 4.0, reach: 0.5, first: 4, second: 4, hasFinal: true), 1, "끝에서 겹치면 앞 손잡이")
    }

    func testRolesOutOfOrderAreDetected() {
        XCTAssertTrue(inOrder([.l, .l, .v, .t]))
        XCTAssertTrue(inOrder([]))
        XCTAssertFalse(inOrder([.l, .v, .l]))
    }

    func testRestoredRolesWithoutValidBoundariesDoNotFitBar() {
        XCTAssertTrue(fitsBar([], hasFinal: true))
        XCTAssertTrue(fitsBar([.l], hasFinal: true))
        XCTAssertTrue(fitsBar([.l, .v, .t], hasFinal: true))
        XCTAssertFalse(fitsBar([.v, .l], hasFinal: true), "순서 섞임")
        XCTAssertFalse(fitsBar([.l, .t], hasFinal: true), "중성 없이 종성")
        XCTAssertFalse(fitsBar([.v], hasFinal: false), "초성 없음")
    }

    func testDragKeepsBoundariesValid() {
        for n in 1 ... 4 {
            for hasFinal in [true, false] {
                for first in 0 ... n {
                    for second in 0 ... n where validBoundaries(first: first, second: second, count: n, hasFinal: hasFinal) {
                        for handle in hasFinal ? [1, 2] : [1] {
                            for at in -1 ... n + 1 {
                                let r = dragBoundary(handle: handle, at: at, first: first, second: second, count: n)
                                XCTAssertTrue(validBoundaries(first: r.first, second: r.second, count: n, hasFinal: hasFinal),
                                              "\(n) \(hasFinal) (\(first),\(second)) \(handle)→\(at)")
                            }
                        }
                    }
                }
            }
        }
        XCTAssertTrue(dragBoundary(handle: 1, at: 3, first: 1, second: 2, count: 3) == (1, 2), "앞 손잡이는 뒤 손잡이를 넘지 않는다")
        XCTAssertTrue(dragBoundary(handle: 1, at: 3, first: 1, second: 3, count: 3) == (3, 3), "끝에서는 겹칠 수 있다")
        XCTAssertTrue(dragBoundary(handle: 2, at: 1, first: 1, second: 3, count: 3) == (1, 2), "중성은 비울 수 없다")
    }

    func testBoundaryBarPinsRolesAndLaterStrokesFollow() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        let ids = ga.map { session.write($0).strokeId }
        XCTAssertEqual(
            try session.setBoundaries(first: 2, second: 3),
            .assignRoles(sampleId: "sample-AC00", assignments: [RoleAssignment(strokeId: ids[1], role: .l)])
        )
        XCTAssertNil(try session.setBoundaries(first: 2, second: 3), "바뀐 획이 없음")
        XCTAssertFalse(session.needsCheck)
        // 고정한 앞 획은 그대로 두고 새 획만 나눈다.
        session.write([at(0.8, 0.3), at(0.9, 0.3)])
        XCTAssertEqual(session.currentRoles, [.l, .l, .v, .v])
    }

    func testValidBoundariesAllowOnlyTrailingEmptyRoles() {
        XCTAssertTrue(validBoundaries(first: 1, second: 1, count: 1, hasFinal: true)) // 초성만 씀
        XCTAssertTrue(validBoundaries(first: 1, second: 2, count: 2, hasFinal: true)) // 종성 아직
        XCTAssertTrue(validBoundaries(first: 1, second: 2, count: 3, hasFinal: true))
        XCTAssertFalse(validBoundaries(first: 1, second: 1, count: 3, hasFinal: true)) // 중성 없이 종성
        XCTAssertFalse(validBoundaries(first: 0, second: 1, count: 3, hasFinal: true))
        XCTAssertFalse(validBoundaries(first: 1, second: 2, count: 3, hasFinal: false)) // 받침 없는 음절: 두 번째 손잡이는 끝
        XCTAssertTrue(validBoundaries(first: 3, second: 3, count: 3, hasFinal: false))
    }

    func testUndoRemovesLastStrokeAndResplits() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        let ids = ga.map { session.write($0).strokeId }
        XCTAssertEqual(try session.undoLast(), [.undoStroke(strokeId: ids[2])])
        XCTAssertEqual(session.currentRoles, [.l, .v])
        _ = try session.undoLast()
        _ = try session.undoLast()
        XCTAssertTrue(try session.undoLast().isEmpty)
    }

    func testRewriteClearsWholeSample() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        let ids = ga.map { session.write($0).strokeId }
        let (commands, removed) = try session.rewriteSample()
        XCTAssertEqual(commands, [.rewriteRole(sampleId: "sample-AC00", role: .l), .rewriteRole(sampleId: "sample-AC00", role: .v)])
        XCTAssertEqual(removed, ids)
        XCTAssertTrue(session.currentStrokeIds.isEmpty)
        XCTAssertTrue(try session.rewriteSample().commands.isEmpty, "빈 표본은 명령 없음")
    }

    func testIncompleteSampleNeedsConfirmation() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        session.write(ga[0])
        XCTAssertNil(try session.completeSample(), "한 획으로는 모든 역할을 채울 수 없음")
        XCTAssertThrowsError(try session.nextSample()) { XCTAssertEqual($0 as? CaptureSessionError, .roleEmpty(.v)) }
        try session.nextSample(force: true)
        XCTAssertEqual(session.currentSample.character, "고")
        XCTAssertTrue(session.currentRoles.isEmpty)
    }

    func testEveryListedSyllableHasGhost() throws {
        // 표준 목록 전체에 안내 글자와 구역 표가 있어야 자동으로 나눌 수 있다.
        for s in SampleSpec.standard { XCTAssertTrue(RoleGuide.hasGhost(s), s.character) }
        XCTAssertFalse(RoleGuide.hasGhost(try XCTUnwrap(SampleSpec(character: "뷁"))))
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

    /// `drawingDidChange`와 같은 경로: 세션이 명령을 만들고 원본 직렬화는 저장 큐에 맡긴다. 역할 재배정도 한 묶음으로 넣는다.
    private func write(_ session: CaptureSession, _ queue: SaveQueue, _ points: [(CGFloat, CGFloat)]) {
        let pk = pkStroke(points)
        queue.enqueue(session.commitStroke(pk).commands, nativeOriginal: pk)
    }

    private func skip(_ session: CaptureSession, to character: String) throws {
        while session.currentSample.character != character { try session.nextSample(force: true) }
    }

    /// '각'을 한 번에 쓴다: ㄱ, ㅏ 두 획, 받침 ㄱ.
    private func writeGak(_ session: CaptureSession, _ queue: SaveQueue) {
        write(session, queue, [(120, 220), (250, 220), (240, 380)])
        write(session, queue, [(360, 210), (360, 420)])
        write(session, queue, [(360, 300), (440, 300)])
        write(session, queue, [(180, 460), (420, 460), (400, 580)])
    }

    func testWritesGakThenFixUndoRewriteAndSurvivesReopen() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        try skip(session, to: "각")
        var queue: SaveQueue? = self.queue()
        writeGak(session, queue!)

        var strokes = try active(queue!)
        XCTAssertEqual(strokes.map(\.role), [.l, .v, .v, .t])
        XCTAssertEqual(strokes.map(\.order), [0, 1, 2, 3])
        XCTAssertTrue(strokes.allSatisfy { $0.syllable == 0xAC01 && $0.layout.hasFinal })

        // 경계 막대로 곁획을 받침으로 고치면 저장소도 같은 역할이다.
        queue!.enqueue(try XCTUnwrap(try session.setBoundaries(first: 1, second: 2)))
        XCTAssertEqual(try active(queue!).map(\.role), [.l, .v, .t, .t])

        // 받침 되돌리기, 글자 다시 쓰기
        queue!.enqueue(try session.undoLast())
        XCTAssertEqual(try active(queue!).count, 3)
        queue!.enqueue(try session.rewriteSample().commands)
        strokes = try active(queue!)
        XCTAssertTrue(strokes.isEmpty)
        let revision = try XCTUnwrap(settledStatus(queue!)).revision

        // 다시 열어도 리비전이 이어지고, 네이티브 원본은 고아 정리에서 살아남는다.
        queue = nil
        let files = root.appendingPathComponent("files")
        let originals = try FileManager.default.contentsOfDirectory(atPath: files.path).filter { $0.contains("-native-") }
        XCTAssertEqual(originals.count, 4)

        let reopened = self.queue()
        let status = settledStatus(reopened)
        XCTAssertEqual(status?.revision, revision)
        XCTAssertNil(status?.lastError)
        XCTAssertTrue(try sample(reopened, "sample-AC12").isEmpty)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: files.path).filter { $0.contains("-native-") }.count, 4)
    }

    /// 뒤 획 때문에 바뀐 앞 획의 역할이 획 저장과 한 묶음으로 저장되고, 되돌리면 되돌아간다. 원본은 새 획에 붙는다.
    func testAutomaticReassignIsSavedWithStrokeAndUndone() throws {
        let session = CaptureSession(samples: [try XCTUnwrap(SampleSpec(character: "값"))])
        let queue = self.queue()
        gan.forEach { write(session, queue, $0) }
        XCTAssertEqual(try active(queue).map(\.role), [.l, .l, .v, .v])
        XCTAssertEqual(try active(queue).map(\.role), session.currentRoles)
        XCTAssertEqual(settledStatus(queue)?.revision, 5, "획 4 + 재배정 1: 묶음이어도 명령마다 리비전이 오른다")
        XCTAssertTrue(try sample(queue, "sample-AC12").allSatisfy { $0.nativeOriginal != nil })

        let undo = try session.undoLast()
        XCTAssertEqual(undo.count, 2)
        queue.enqueue(undo)
        XCTAssertEqual(try active(queue).map(\.role), [.l, .v, .v])
    }

    /// 다시 연 세션은 저장된 역할을 고정한다. 새 획이 와도 앞 획은 바뀌지 않는다.
    func testRestoredRolesStayPinned() throws {
        let queue = self.queue()
        let spec = try XCTUnwrap(SampleSpec(character: "값"))
        let first = CaptureSession(samples: [spec])
        gan.prefix(2).forEach { write(first, queue, $0) }
        let second = CaptureSession(samples: [spec])
        second.restore(from: try waitFor { queue.loadResumeState(completion: $0) })
        XCTAssertEqual(second.currentRoles, [.l, .v])
        gan.dropFirst(2).forEach { write(second, queue, $0) }
        // 둘째 획이 중성으로 고정돼 ㅏ(2획) 다음 획은 받침이다.
        XCTAssertEqual(second.currentRoles, [.l, .v, .v, .t])
        XCTAssertEqual(try active(queue).map(\.role), second.currentRoles)
    }

    /// 단계 입력으로 역할 순서가 섞인 채 저장된 표본: 복원한 역할은 그대로 두고, 새 획은 그 뒤 역할로 나눈다.
    func testRestoredOutOfOrderRolesKeepLabelsAndSplitNewStrokes() throws {
        let queue = self.queue()
        let spec = try XCTUnwrap(SampleSpec(character: "값"))
        let first = CaptureSession(samples: [spec])
        var vowel = first.write(gan[2])
        vowel.role = .v
        var initial = first.write(gan[0])
        initial.role = .l
        queue.enqueue([.commitStroke(stroke: vowel), .commitStroke(stroke: initial)])

        let second = CaptureSession(samples: [spec])
        second.restore(from: try waitFor { queue.loadResumeState(completion: $0) })
        XCTAssertFalse(second.rolesFitBar)
        write(second, queue, [at(0.2, 0.7), at(0.2, 0.9), at(0.8, 0.9)]) // 받침 ㄴ
        XCTAssertEqual(second.currentRoles, [.v, .l, .t])
        XCTAssertEqual(try active(queue).map(\.role), second.currentRoles)
    }

    /// 묶음은 함께 저장되거나 함께 남는다. 되돌릴 획이 없으면 같은 묶음의 새 획도 저장되지 않고 대기열에 남는다.
    func testFailingBatchKeepsAllItsCommands() {
        let queue = self.queue()
        let stroke = CaptureSession(samples: SampleSpec.prototype).write(ga[0])
        queue.enqueue([.commitStroke(stroke: stroke), .undoStroke(strokeId: "missing")])
        let status = settledStatus(queue)
        XCTAssertEqual(status?.revision, 0)
        XCTAssertEqual(status?.pending, 1)
        XCTAssertNotNil(status?.lastError)
    }

    /// 재배정 대상이 없으면 재배정만 버린다. 같은 묶음의 새 획은 저장되고 대기열이 막히지 않는다.
    func testMissingReassignTargetDropsOnlyReassign() throws {
        let queue = self.queue()
        let pk = pkStroke(ga[0])
        let stroke = CaptureSession(samples: SampleSpec.prototype).write(ga[0])
        let reassign = Command.assignRoles(sampleId: stroke.sampleId, assignments: [RoleAssignment(strokeId: "missing", role: .v)])
        queue.enqueue([.commitStroke(stroke: stroke), reassign], nativeOriginal: pk)
        let status = settledStatus(queue)
        XCTAssertEqual(status?.revision, 1)
        XCTAssertEqual(status?.pending, 0)
        XCTAssertNotNil(status?.lastError, "버린 재배정을 알린다")
        XCTAssertEqual(try active(queue), [stroke])
        XCTAssertNotNil(try sample(queue, stroke.sampleId).first?.nativeOriginal, "원본도 붙는다")
    }

    /// PencilKit에서 변환한 캔버스 좌표 획으로 Rust 생성 경로가 검증된 TTF를 게시한다.
    func testGeneratesFontFromCapturedStrokes() throws {
        let session = CaptureSession(samples: SampleSpec.prototype)
        try skip(session, to: "각")
        let queue = self.queue()
        writeGak(session, queue)

        // 대기 명령을 먼저 커밋하므로 저장이 끝나기를 따로 기다리지 않는다.
        let font = try waitFor { queue.generate(family: "테스트", completion: $0) }
        XCTAssertEqual(font.revision, settledStatus(queue)?.revision)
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

    /// 리뷰 #2: 다시 연 세션이 이전 획과 순서 번호를 겹치지 않고, 첫 미완료 표본에서 이어진다.
    func testRestoredSessionContinuesWithoutOrderCollision() throws {
        let queue = self.queue()
        let first = CaptureSession(samples: SampleSpec.prototype)
        write(first, queue, [(120, 220), (250, 380)])   // 가 ㄱ
        write(first, queue, [(360, 210), (360, 420)])   // 가 ㅏ
        try first.nextSample()
        write(first, queue, [(150, 220), (400, 220)])   // 고 ㄱ

        let second = CaptureSession(samples: SampleSpec.prototype)
        second.restore(from: try waitFor { queue.loadResumeState(completion: $0) })
        XCTAssertEqual(second.currentSample.character, "고")
        XCTAssertEqual(second.currentRoles, [.l])
        write(second, queue, [(250, 300), (250, 420)])  // 고 ㅗ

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
        for _ in 0 ..< 2 { queue.enqueue(try first.undoLast()) }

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

    /// 진행 상태 저장이 한 번 실패해도 버려지지 않고, 저장소가 돌아오면 스스로 다시 써서 같은 값이 남는다(가장 최근 값만).
    func testFailedProgressWriteIsRetriedWithTheLatestValue() throws {
        let failing = LockedFlag(true)
        let queue = self.queue(retryInterval: 0.05, openStore: { path in
            if failing.value { throw BridgeError.Store(detail: "locked") }
            return try StoreHandle.open(rootDir: path)
        })
        queue.saveProgress(Progress(stage: .generating))
        let fix = FixPlan(characters: "뇨봐", sampleIds: ["fix-1", "fix-2"], groupLabel: "다시 쓰기")
        queue.saveProgress(Progress(stage: .fixing, fix: fix))
        failing.value = false
        let done = expectation(description: "progress persisted")
        func poll(_ left: Int) {
            queue.loadProgress { p in
                if p.stage == .fixing { XCTAssertEqual(p.fix, fix); return done.fulfill() }
                if left == 0 { XCTFail("진행 상태가 저장되지 않음: \(p)"); return done.fulfill() }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { poll(left - 1) }
            }
        }
        poll(40)
        wait(for: [done], timeout: 20)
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
        // 리비전은 명령마다 오르므로 획 저장 명령만 넣어 획 수와 맞춘다.
        for i in 0 ..< count - 1 { queue.enqueue(.commitStroke(stroke: session.write([(120, 220 + CGFloat(i)), (250, 380)]))) }
        XCTAssertEqual(settledStatus(queue)?.backlogged, true)
        queue.enqueue(.commitStroke(stroke: session.write([(130, 230), (260, 390)])))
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

#if canImport(UIKit)
import UIKit

/// 폰트 굵기의 출처인 PencilKit 비트맵에서 굵기를 정하는 것은 점의 `size`다(필압은 쓰는 순간 PencilKit이 `size`로 환산해 저장한다).
/// `force`만 바꿔서는 굵기가 달라지지 않으므로, 필압이 폰트에 들어가려면 원본(`nativeOriginal`)의 `size`가 보존돼야 한다.
final class PressureThicknessTests: XCTestCase {
    private let frame = CGRect(x: 0, y: 0, width: 400, height: 400)

    private func darkPixels(_ stroke: PKStroke) throws -> Int {
        let image = PKDrawing(strokes: [stroke]).image(from: frame, scale: 1)
        let cg = try XCTUnwrap(image.cgImage)
        var alpha = [UInt8](repeating: 0, count: 400 * 400)
        try alpha.withUnsafeMutableBytes { raw in
            let ctx = try XCTUnwrap(CGContext(data: raw.baseAddress, width: 400, height: 400, bitsPerComponent: 8, bytesPerRow: 400, space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.alphaOnly.rawValue))
            ctx.draw(cg, in: frame)
        }
        return alpha.filter { $0 > 127 }.count
    }

    private func penStroke(force: CGFloat, size: CGFloat) -> PKStroke {
        let pts = (0...20).map { i in
            PKStrokePoint(location: CGPoint(x: 50 + CGFloat(i) * 15, y: 200), timeOffset: Double(i) * 0.008,
                          size: CGSize(width: size, height: size), opacity: 1, force: force, azimuth: 0, altitude: .pi / 2)
        }
        return PKStroke(ink: PKInk(.pen, color: .black), path: PKStrokePath(controlPoints: pts, creationDate: Date()))
    }

    func testPointSizeDrivesThicknessButForceAloneDoesNot() throws {
        XCTAssertEqual(try darkPixels(penStroke(force: 0.1, size: 6)), try darkPixels(penStroke(force: 4, size: 6)))
        XCTAssertGreaterThan(try darkPixels(penStroke(force: 1, size: 12)), try darkPixels(penStroke(force: 1, size: 6)))
    }

    /// 원본이 없어도(공통 획 복원) 저장된 필압이 굵기 차이로 남는다.
    func testCommonRestoreKeepsPressureThickness() throws {
        func restored(pressure: CGFloat) throws -> Int {
            let pk = penStroke(force: pressure * StrokeConverter.maxForce, size: 6)
            let c = StrokeContext(sampleId: "s", role: .l, syllable: 0xAC00, layout: SampleSpec.prototype[0].layout, cellRect: frame, toolWidth: 6)
            let common = StrokeConverter.convert(pk, context: c, strokeId: "id", order: 0)
            let s = SavedStroke(stroke: common, nativeOriginal: nil)
            return try darkPixels(try XCTUnwrap(StrokeRestorer.restore(s, into: frame, ink: PKInk(.pen, color: .black))))
        }
        XCTAssertGreaterThan(try restored(pressure: 1), Int(Double(try restored(pressure: 0.1)) * 1.3))
    }

    /// 원본으로 복원하면 저장된 `size`가 그대로 유지된다.
    func testNativeOriginalKeepsSize() throws {
        let pk = penStroke(force: 1, size: 12)
        let c = StrokeContext(sampleId: "s", role: .l, syllable: 0xAC00, layout: SampleSpec.prototype[0].layout, cellRect: frame, toolWidth: 6)
        let common = StrokeConverter.convert(pk, context: c, strokeId: "id", order: 0)
        let native = try XCTUnwrap(StrokeRestorer.restore(SavedStroke(stroke: common, nativeOriginal: StrokeConverter.nativeOriginal(pk)), into: frame, ink: PKInk(.pen, color: .black)))
        XCTAssertEqual(try darkPixels(native), try darkPixels(pk), accuracy: 50)
    }
}
#endif
