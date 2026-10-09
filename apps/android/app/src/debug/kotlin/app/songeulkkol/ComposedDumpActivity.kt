package app.songeulkkol

import android.os.Bundle
import android.util.Log
import android.widget.TextView
import androidx.activity.ComponentActivity
import java.io.File

/**
 * 앱의 「AI로 만들기」와 같은 호출(`SaveQueue.generateComposedSeg`)을 하고 결과 폰트를 `files/dm/composed.ttf`에 쓴다(Mac에서 가져와 본다).
 * `adb shell am start -n com.gockbobstudio.songeulkkol/app.songeulkkol.ComposedDumpActivity`
 */
class ComposedDumpActivity : ComponentActivity() {
    private companion object {
        const val TAG = "SongeulkkolComposed"
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val log = TextView(this).apply { textSize = 14f; setPadding(32, 96, 32, 32); text = "생성 중..." }
        setContentView(log)
        val started = System.nanoTime()
        (application as SongeulkkolApp).ai.saveQueue.generateComposedSeg(
            "손글꼴 AI",
            DmFontGenerator(applicationContext)::generate,
            SegModel(applicationContext, log = { Log.i(TAG, it) })::run,
        ) { result ->
            val message = result.fold(
                { font ->
                    File(File(filesDir, "dm").apply { mkdirs() }, "composed.ttf").writeBytes(font.data)
                    "완료: 폰트 ${font.ai?.mapped?.length}자, 조각 못 뗀 슬롯 ${font.askSlots.size}개, ${"%.1f".format((System.nanoTime() - started) / 1e9)}초"
                },
                { "실패: $it" },
            )
            Log.i(TAG, message)
            log.text = message
        }
    }
}
