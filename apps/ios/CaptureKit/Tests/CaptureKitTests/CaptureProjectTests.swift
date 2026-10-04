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
}
