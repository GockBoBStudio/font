package app.songeulkkol.ads

import android.app.Activity
import android.content.Context
import android.util.Log
import app.songeulkkol.BuildConfig
import com.google.android.gms.ads.AdError
import com.google.android.gms.ads.AdRequest
import com.google.android.gms.ads.FullScreenContentCallback
import com.google.android.gms.ads.LoadAdError
import com.google.android.gms.ads.rewarded.RewardedAd
import com.google.android.gms.ads.rewarded.RewardedAdLoadCallback

/**
 * 보상형 광고 한 개를 미리 불러 두고 보여 준다. 광고 객체는 한 번 보여 주면 못 쓰므로 닫히면 다음 것을 불러온다.
 * 메인 스레드에서만 쓴다. 단위 ID는 `BuildConfig.ADMOB_REWARDED_UNIT_ID`(build.gradle.kts, 기본은 구글 테스트 ID).
 */
class RewardedAdLoader(context: Context) {
    private val appContext = context.applicationContext
    private var ad: RewardedAd? = null
    private var sdkReady = false
    private var preloadWanted = false

    var isLoading = false
        private set
    val isReady get() = ad != null

    /** 광고 SDK 초기화가 끝났다. 그 전에 미뤄 둔 불러오기를 시작한다. */
    fun onSdkReady() {
        sdkReady = true
        if (preloadWanted) preload()
    }

    /** 준비된 광고가 없고 불러오는 중도 아니면 불러온다. SDK 초기화가 끝나기 전이면 끝난 뒤로 미룬다. */
    fun preload() {
        if (!sdkReady) {
            preloadWanted = true
            return
        }
        if (ad != null || isLoading) return
        isLoading = true
        RewardedAd.load(
            appContext,
            BuildConfig.ADMOB_REWARDED_UNIT_ID,
            AdRequest.Builder().build(),
            object : RewardedAdLoadCallback() {
                override fun onAdLoaded(loaded: RewardedAd) {
                    ad = loaded
                    isLoading = false
                }

                override fun onAdFailedToLoad(error: LoadAdError) {
                    Log.w(TAG, "보상형 광고를 불러오지 못함: ${error.code} ${error.message}")
                    isLoading = false
                }
            },
        )
    }

    /**
     * 준비된 광고를 보여 준다. [onEarned]는 보상을 받았을 때, [onClosed]는 광고가 닫히거나 보여 주지 못했을 때(`failed`) 한 번 불린다.
     * 준비된 광고가 없어도 `onClosed(true)`가 불린다.
     */
    fun show(activity: Activity, onEarned: () -> Unit, onClosed: (failed: Boolean) -> Unit) {
        val shown = ad
        if (shown == null) {
            preload()
            onClosed(true)
            return
        }
        ad = null
        fun close(failed: Boolean) {
            onClosed(failed)
            preload()
        }
        shown.fullScreenContentCallback = object : FullScreenContentCallback() {
            override fun onAdDismissedFullScreenContent() = close(false)

            override fun onAdFailedToShowFullScreenContent(error: AdError) {
                Log.w(TAG, "보상형 광고를 보여 주지 못함: ${error.code} ${error.message}")
                close(true)
            }
        }
        shown.show(activity) { onEarned() }
    }

    private companion object {
        const val TAG = "SongeulkkolAds"
    }
}
