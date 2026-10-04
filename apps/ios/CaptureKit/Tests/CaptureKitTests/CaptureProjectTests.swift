import XCTest
@testable import CaptureKit

/// 글자 고치기 세션(`beginFix`/`endFix`). Android `CaptureProjectTest`와 같은 시나리오다.
final class CaptureProjectTests: XCTestCase {
    private var root: URL!
    private var project: CaptureProject!

    override func setUpWithError() throws {
        root = FileManager.default.temporaryDirectory.appendingPathComponent("capture-project-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        project = CaptureProject(rootDir: root, projectId: "p", projectName: "t")
    }

    override func tearDown() {
        project = nil
        try? FileManager.default.removeItem(at: root)
    }

    func testBeginFixWithSeveralCharactersMakesOneSamplePerCharacter() {
        let now = Date(timeIntervalSince1970: 1)
        XCTAssertTrue(project.beginFix(["뇨", "봐", "퀴"], groupLabel: "써 주세요", now: now))
        XCTAssertTrue(project.isFixing)
        XCTAssertEqual(project.session.samples.map(\.character).joined(), "뇨봐퀴")
        // 글자마다 다른 새 표본 ID라 이전에 쓴 표본을 덮지 않고 슬롯 원본만 새로 쓴 것으로 바뀐다.
        let ids = project.session.samples.map(\.sampleId)
        XCTAssertEqual(Set(ids).count, 3)
        XCTAssertTrue(ids.allSatisfy { $0.hasPrefix("fix-") && $0.hasSuffix("-1000") })
        XCTAssertEqual(project.session.samples.first?.groupLabel, "써 주세요")
    }

    func testBeginFixRejectsNonSyllablesAndKeepsTheSession() {
        let main = project.session
        XCTAssertFalse(project.beginFix(["가", "a"], groupLabel: "써 주세요"))
        XCTAssertFalse(project.beginFix([], groupLabel: "써 주세요"))
        XCTAssertFalse(project.isFixing)
        XCTAssertTrue(project.session === main)
    }

    func testBeginFixWithOneCharacterKeepsTheSingleCharacterFlow() {
        XCTAssertTrue(project.beginFix("뇨", now: Date(timeIntervalSince1970: 0.5)))
        XCTAssertEqual(project.session.samples.count, 1)
        XCTAssertEqual(project.session.samples[0].sampleId, "fix-B1E8-500")
        XCTAssertEqual(project.session.samples[0].groupLabel, "고치기")
    }

    func testDuplicateCharactersCollapseAndEndFixReturnsTheMainSession() {
        let main = project.session
        XCTAssertTrue(project.beginFix(["뇨", "뇨", "봐"], groupLabel: "써 주세요"))
        XCTAssertEqual(project.session.samples.count, 2)
        project.endFix()
        XCTAssertFalse(project.isFixing)
        XCTAssertTrue(project.session === main)
    }

    /// 진행 상태는 두 앱이 같은 한 줄로 저장하고, 못 알아보면 아무것도 하지 않던 상태다. Android `CaptureProjectTest`와 같다.
    func testProgressRoundTripsAndFallsBackWhenUnreadable() {
        let p = Progress(stage: .fixing, adEarned: true, selected: [3, 40], fix: FixPlan(characters: "뇨봐", sampleIds: ["fix-1", "fix-2"], groupLabel: "다시 쓰기"))
        XCTAssertEqual(Progress.decode(p.encode()), p)
        XCTAssertEqual(Progress.decode(nil), Progress())
        XCTAssertEqual(Progress.decode("garbage"), Progress())
        XCTAssertEqual(Progress.decode(Progress(stage: .review, selected: [7]).encode()), Progress(stage: .review, selected: [7]))
        // 글자 수와 표본 ID 수가 다르면 다시 쓰기 목록은 버린다.
        XCTAssertNil(Progress.decode("v1\tfixing\t0\t\t다시 쓰기\t뇨봐\tfix-1").fix)
        // 모두 해제한 빈 선택도 저장한 것이라 처음 상태와 구분된다.
        XCTAssertEqual(Progress.decode(Progress(stage: .review, touched: true).encode()), Progress(stage: .review, touched: true))
        XCTAssertFalse(Progress.decode(Progress(stage: .review).encode()).touched)
        // Android가 적은 한 줄도 읽는다.
        XCTAssertEqual(Progress.decode("v1\treview\t1\t5,9\t\t\t"), Progress(stage: .review, adEarned: true, selected: [5, 9]))
    }

    /// 검수에서 시작한 다시 쓰기를 취소하면 그때 고른 조각 그대로 검수로 돌아가고, 다른 곳에서 시작했으면 완성·작성으로 돌아간다.
    func testCancelFixReturnsToWhereItStarted() {
        project.setProgress(Progress(stage: .review))
        XCTAssertTrue(project.beginFix(["뇨"], groupLabel: "다시 쓰기", review: [3, 8], now: Date(timeIntervalSince1970: 1)))
        project.cancelFix(built: true)
        XCTAssertEqual(project.progress, Progress(stage: .review, selected: [3, 8], touched: true))

        // 고른 조각이 없어도 검수에서 시작했으면 검수로 돌아간다.
        XCTAssertTrue(project.beginFix(["뇨"], groupLabel: "다시 쓰기", review: [], now: Date(timeIntervalSince1970: 2)))
        project.cancelFix(built: true)
        XCTAssertEqual(project.progress, Progress(stage: .review, touched: true))

        XCTAssertTrue(project.beginFix("뇨", now: Date(timeIntervalSince1970: 3)))
        project.cancelFix(built: true)
        XCTAssertEqual(project.progress, Progress(stage: .done))
        XCTAssertTrue(project.beginFix("뇨", now: Date(timeIntervalSince1970: 4)))
        project.cancelFix(built: false)
        XCTAssertEqual(project.progress, Progress(stage: .writing))
    }

    /// 다시 쓰기 중에 앱이 종료돼도 같은 글자·표본 ID로 다시 쓰기 세션이 돌아온다.
    func testFixSessionSurvivesRestart() throws {
        XCTAssertTrue(project.beginFix(["뇨", "봐"], groupLabel: "다시 쓰기", now: Date(timeIntervalSince1970: 77)))
        let ids = project.session.samples.map(\.sampleId)
        // 저장 큐에서 진행 상태까지 쓰일 때까지 기다린 뒤 프로젝트를 놓고(저장소 연결을 닫는다) 새로 연다.
        let saved = expectation(description: "saved")
        project.saveQueue.loadProgress { p in
            XCTAssertEqual(p.stage, .fixing)
            saved.fulfill()
        }
        wait(for: [saved], timeout: 10)
        project = nil
        project = CaptureProject(rootDir: root, projectId: "p", projectName: "t")
        let done = expectation(description: "restore")
        project.restoreIfNeeded { result in
            if case .failure = result { XCTFail("복원 실패") }
            done.fulfill()
        }
        wait(for: [done], timeout: 10)
        XCTAssertTrue(project.isFixing)
        XCTAssertEqual(project.session.samples.map(\.character).joined(), "뇨봐")
        XCTAssertEqual(project.session.samples.map(\.sampleId), ids)
        XCTAssertEqual(project.progress.stage, .fixing)
    }
}
