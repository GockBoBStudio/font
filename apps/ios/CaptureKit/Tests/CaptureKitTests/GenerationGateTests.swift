import XCTest
@testable import CaptureKit

/// Android `GenerationGateTest`와 같은 시나리오다.
final class GenerationGateTests: XCTestCase {
    private var delivered: [String] = []
    private var cancels = 0
    private var gate: GenerationGate<String>!

    override func setUp() {
        delivered = []
        cancels = 0
        gate = GenerationGate(deliver: { self.delivered.append($0) }, cancel: { self.cancels += 1 })
    }

    func testResultBeforeRewardIsDeliveredAtReward() {
        gate.onResult("a")
        XCTAssertEqual(delivered, [])
        gate.onEarned()
        XCTAssertEqual(delivered, ["a"])
        gate.onAdClosed()
        XCTAssertEqual(cancels, 0)
    }

    func testRewardBeforeResultIsDeliveredAtResult() {
        gate.onEarned()
        gate.onAdClosed()
        XCTAssertEqual(delivered, [])
        gate.onResult("a")
        XCTAssertEqual(delivered, ["a"])
        XCTAssertEqual(cancels, 0)
    }

    func testClosingWithoutRewardCancelsAndDropsAnArrivedResult() {
        gate.onResult("a")
        gate.onAdClosed()
        XCTAssertTrue(gate.isCancelled)
        XCTAssertEqual(cancels, 1)
        gate.onEarned()
        XCTAssertEqual(delivered, [])
    }

    func testResultArrivingAfterCancelIsDropped() {
        gate.onAdClosed()
        gate.onResult("a")
        XCTAssertEqual(delivered, [])
        XCTAssertEqual(cancels, 1)
    }

    func testCancelIsCalledOnlyOnce() {
        gate.onAdClosed()
        gate.onAdClosed()
        gate.onDestroy()
        XCTAssertEqual(cancels, 1)
    }

    func testDestroyAfterDeliveryDoesNotCancel() {
        gate.onEarned()
        gate.onResult("a")
        gate.onDestroy()
        XCTAssertFalse(gate.isCancelled)
        XCTAssertEqual(cancels, 0)
    }

    func testDestroyBeforeDeliveryCancelsAndDropsLateEvents() {
        gate.onResult("a")
        gate.onDestroy()
        XCTAssertTrue(gate.isCancelled)
        gate.onEarned()
        gate.onResult("b")
        XCTAssertEqual(delivered, [])
    }

    func testOnlyTheFirstResultIsDelivered() {
        gate.onEarned()
        gate.onResult("a")
        gate.onResult("b")
        gate.onEarned()
        XCTAssertEqual(delivered, ["a"])
    }

    func testThrowIfCancelledThrowsOnlyAfterCancel() throws {
        try gate.throwIfCancelled()
        gate.onAdClosed()
        XCTAssertThrowsError(try gate.throwIfCancelled()) { XCTAssertTrue($0 is GenerationCancelled) }
    }
}
