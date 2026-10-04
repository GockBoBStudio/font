import CaptureKit
import UIKit

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    /// 보상형 광고(AI로 만들기와 나란히 보여 준다). 광고 SDK는 앱이 시작할 때 한 번 시작한다.
    static let ads = RewardedAdLoader()

    func application(_: UIApplication, didFinishLaunchingWithOptions _: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        Self.ads.start()
        return true
    }
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?
    private var flushTask = UIBackgroundTaskIdentifier.invalid
    func scene(_ scene: UIScene, willConnectTo _: UISceneSession, options _: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        // 내비게이션은 호스트가 소유한다. 이후 Flutter add-to-app 화면도 이 스택에 올린다.
        let window = UIWindow(windowScene: scene)
        // 화면마다 자기 도구줄을 그린다(시안: 모든 동작은 위쪽 도구줄).
        let nav = UINavigationController(rootViewController: HomeViewController())
        nav.setNavigationBarHidden(true, animated: false)
        window.rootViewController = nav
        window.makeKeyAndVisible()
        self.window = window
    }

    /// 대기 중인 저장을 끝낼 시간을 요청한다. 실패한 작업은 대기열에 남아 다음 실행 중 재시도된다.
    func sceneDidEnterBackground(_: UIScene) {
        guard flushTask == .invalid else { return }
        flushTask = UIApplication.shared.beginBackgroundTask(withName: "save-flush") { [weak self] in self?.endFlushTask() }
        let group = DispatchGroup()
        for queue in FontLibrary.shared.openProjects.map(\.saveQueue) {
            group.enter()
            queue.flush { _ in group.leave() }
        }
        group.notify(queue: .main) { [weak self] in self?.endFlushTask() }
    }

    private func endFlushTask() {
        guard flushTask != .invalid else { return }
        UIApplication.shared.endBackgroundTask(flushTask)
        flushTask = .invalid
    }
}
