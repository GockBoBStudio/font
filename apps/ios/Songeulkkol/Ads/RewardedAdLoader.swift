import GoogleMobileAds
import UIKit

/// 보상형 광고 한 개를 미리 불러 두고 보여 준다(Android `RewardedAdLoader`와 같다). 광고 객체는 한 번 보여 주면 못 쓰므로 닫히면
/// 다음 것을 불러온다. 메인 스레드에서만 쓴다. 단위 ID는 Info.plist `AdMobRewardedUnitId`(빌드 설정 `ADMOB_REWARDED_UNIT_ID`,
/// debug는 항상 구글 테스트 ID).
final class RewardedAdLoader: NSObject, FullScreenContentDelegate {
    private var ad: RewardedAd?
    private var sdkReady = false
    private var preloadWanted = false
    private var onClosed: ((_ failed: Bool) -> Void)?

    private(set) var isLoading = false
    var isReady: Bool { ad != nil }

    private let unitId: String = Bundle.main.object(forInfoDictionaryKey: "AdMobRewardedUnitId") as? String ?? ""

    /// 광고 SDK를 시작한다. 끝나면 그 전에 미뤄 둔 불러오기를 시작한다.
    func start() {
        Self.warnIfMixed()
        MobileAds.shared.start { [weak self] _ in
            DispatchQueue.main.async {
                self?.sdkReady = true
                if self?.preloadWanted == true { self?.preload() }
            }
        }
    }

    /// release에서 테스트 ID가 남았거나 실제 ID와 테스트 ID가 섞였을 때 알린다(빌드는 막지 않는다).
    private static func warnIfMixed() {
        #if !DEBUG
            let testApp = "ca-app-pub-3940256099942544~1458002511", testUnit = "ca-app-pub-3940256099942544/1712485313"
            let app = Bundle.main.object(forInfoDictionaryKey: "GADApplicationIdentifier") as? String
            let unit = Bundle.main.object(forInfoDictionaryKey: "AdMobRewardedUnitId") as? String
            if app == testApp || unit == testUnit {
                NSLog("경고: release 빌드가 AdMob 테스트 ID를 쓴다. Local.xcconfig에 ADMOB_REAL_APP_ID·ADMOB_REAL_REWARDED_UNIT_ID를 둘 다 넣어야 한다.")
            }
        #endif
    }

    /// 준비된 광고가 없고 불러오는 중도 아니면 불러온다. SDK 시작이 끝나기 전이면 끝난 뒤로 미룬다.
    func preload() {
        guard sdkReady else {
            preloadWanted = true
            return
        }
        guard ad == nil, !isLoading else { return }
        isLoading = true
        RewardedAd.load(with: unitId, request: Request()) { [weak self] loaded, error in
            DispatchQueue.main.async {
                self?.isLoading = false
                if let loaded {
                    self?.ad = loaded
                } else {
                    NSLog("보상형 광고를 불러오지 못함: %@", error?.localizedDescription ?? "?")
                }
            }
        }
    }

    /// 준비된 광고를 `viewController` 위에 보여 준다. `onEarned`는 보상을 받았을 때, `onClosed`는 광고가 닫히거나 보여 주지 못했을 때(`failed`)
    /// 한 번 불린다. 준비된 광고가 없어도 `onClosed(true)`가 불린다. `viewController`는 지금 화면 맨 위에 떠 있는 것이어야 한다
    /// (이미 모달이 떠 있는 화면 아래에서 부르면 보여 주지 못한다).
    func show(from viewController: UIViewController, onEarned: @escaping () -> Void, onClosed: @escaping (_ failed: Bool) -> Void) {
        guard let shown = ad else {
            preload()
            return onClosed(true)
        }
        ad = nil
        self.onClosed = onClosed
        shown.fullScreenContentDelegate = self
        shown.present(from: viewController) { onEarned() }
    }

    private func close(failed: Bool) {
        let done = onClosed
        onClosed = nil
        done?(failed)
        preload()
    }

    func adDidDismissFullScreenContent(_: FullScreenPresentingAd) {
        close(failed: false)
    }

    func ad(_: FullScreenPresentingAd, didFailToPresentFullScreenContentWithError error: Error) {
        NSLog("보상형 광고를 보여 주지 못함: %@", error.localizedDescription)
        close(failed: true)
    }
}
