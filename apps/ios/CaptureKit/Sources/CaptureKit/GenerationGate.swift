import Foundation

/// 생성 스레드가 `GenerationGate.isCancelled`를 보고 던져 생성을 멈춘다.
public struct GenerationCancelled: Error {
    public init() {}
}

/// AI 생성과 보상형 광고가 나란히 진행될 때 결과를 언제 넘기고 언제 버릴지 정한다(Android `GenerationGate`와 같다, UI 의존 없음).
///
/// 결과(성공·실패 모두)는 보상이 확정된 뒤에만 `deliver`로 넘긴다. 보상 없이 광고가 닫히거나 화면이 사라지면
/// `cancel`을 한 번 부르고 그 뒤의 결과는 버린다. `isCancelled`는 생성 스레드가 읽어 중간에 그만두는 데 쓴다.
/// 모든 메서드는 메인 스레드에서 부른다(`isCancelled` 읽기만 어느 스레드든 된다).
public final class GenerationGate<T> {
    private let deliver: (T) -> Void
    private let cancel: () -> Void
    private let lock = NSLock()
    private var cancelled = false
    private var earned = false
    private var done = false
    /// 보상 전에 도착한 결과(`T`는 `Result`처럼 옵셔널이 아니다).
    private var pending: T?

    public init(deliver: @escaping (T) -> Void, cancel: @escaping () -> Void) {
        self.deliver = deliver
        self.cancel = cancel
    }

    public var isCancelled: Bool {
        lock.lock()
        defer { lock.unlock() }
        return cancelled
    }

    /// 생성이 끝났다. 보상 전이면 붙들어 둔다.
    public func onResult(_ result: T) {
        if isCancelled || done { return }
        if earned { finish(result) } else { pending = result }
    }

    /// 보상을 받았다. 이미 도착한 결과가 있으면 지금 넘긴다.
    public func onEarned() {
        if isCancelled || done { return }
        earned = true
        if let pending { finish(pending) }
    }

    /// 광고가 닫혔다(표시 실패 포함). 보상이 없었으면 취소한다.
    public func onAdClosed() {
        if !earned { abort() }
    }

    /// 화면이 사라졌다. 아직 넘기지 않았다면 취소한다.
    public func onDestroy() {
        if !done { abort() }
    }

    private func finish(_ result: T) {
        done = true
        pending = nil
        deliver(result)
    }

    private func abort() {
        if isCancelled || done { return }
        lock.lock()
        cancelled = true
        lock.unlock()
        pending = nil
        cancel()
    }

    /// 생성 스레드가 단계 경계에서 부른다. 취소됐으면 `GenerationCancelled`를 던져 생성을 멈춘다.
    public func throwIfCancelled() throws {
        if isCancelled { throw GenerationCancelled() }
    }
}
