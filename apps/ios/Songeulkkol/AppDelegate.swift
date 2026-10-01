import CaptureKit
import UIKit

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?
    private var flushTask = UIBackgroundTaskIdentifier.invalid
    /// 저장 큐·세션은 화면이 아니라 프로젝트 단위로 산다. 작성 화면을 다시 열어도 저장소를 다시 열지 않는다.
    private lazy var project = CaptureProject(rootDir: Self.support("projects"), projectId: "prototype", projectName: "프로토타입")
    /// DEBUG 빌드의 손글씨 실험 프로젝트(JAMO_PIPELINE 「손글씨 실험 절차」). 저장소가 배타 잠금이라 폴더를 따로 쓴다. Android와 같다.
    private lazy var experiment: CaptureProject? = {
        #if DEBUG
            CaptureProject(rootDir: Self.support("experiment"), projectId: "experiment", projectName: "손글씨 실험", samples: SampleSpec.experiment)
        #else
            nil
        #endif
    }()

    /// 손글씨 원본이 기기 밖으로 나가지 않게 폴더를 iCloud·기기 백업에서 뺀다(Android `allowBackup="false"`와 같은 정책, DEVELOPMENT 「골격 단계의 결정」).
    private static func support(_ name: String) -> URL {
        var url = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent(name)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? url.setResourceValues(values)
        return url
    }

    func scene(_ scene: UIScene, willConnectTo _: UISceneSession, options _: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        // 내비게이션은 호스트가 소유한다. 이후 Flutter add-to-app 화면도 이 스택에 올린다.
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UINavigationController(rootViewController: HomeViewController(project: project, experiment: experiment))
        window.makeKeyAndVisible()
        self.window = window
    }

    /// 대기 중인 저장을 끝낼 시간을 요청한다. 실패한 작업은 대기열에 남아 다음 실행 중 재시도된다.
    func sceneDidEnterBackground(_: UIScene) {
        guard flushTask == .invalid else { return }
        flushTask = UIApplication.shared.beginBackgroundTask(withName: "save-flush") { [weak self] in self?.endFlushTask() }
        let group = DispatchGroup()
        for queue in [project, experiment].compactMap({ $0?.saveQueue }) {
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
