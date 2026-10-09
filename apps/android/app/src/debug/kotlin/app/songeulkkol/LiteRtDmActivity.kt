package app.songeulkkol

import android.content.Intent
import android.os.Bundle
import android.util.Log
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import java.io.File
import uniffi.mobile_bridge.dmInput

/**
 * 기기 안 AI 생성([DmFontGenerator]) 시험 화면. AI 프로젝트에 쓴 글자로 만들고 단계마다 시간을 남긴다.
 * 쓴 글자 TTF를 입력으로 쓰는 옛 경로(`generateAi`)라 앱의 실제 경로(화면 비트맵 입력, [ComposedDumpActivity])와 다르다.
 * `adb shell am start -n com.gockbobstudio.songeulkkol/app.songeulkkol.LiteRtDmActivity [extra]`
 *
 * - `staged`(기본 true): 미리보기 예문 글자를 먼저 만들어 보여 주고, 나머지를 만들어 같은 리비전으로 다시 게시한다.
 * - `files`(기본 false): 모델을 assets 대신 앱 내부 `files/dm/`에서 읽는다(adb로 넣은 다른 모델 비교).
 * - `weights`(기본 "_wfp16"): 모델 파일 이름 뒤에 붙는 말(""이면 가중치 fp32, `files`와 함께).
 * - `fp16`(기본 true): 디코더 GPU 계산 fp16(`dm_decoder_b32_f16*`). false면 원래 디코더를 fp32로(`files`와 함께).
 * - `gpu`(기본 true): false면 디코더도 CPU.
 * - `inputFile`(기본 false): 입력을 Mac이 만든 `files/dm/dm_input.bin`(`ml/ondevice/make_input.py`)에서 읽는다.
 * - `dump`(기본 false): 끝나면 `files/dm/`에 결과(`out{_f16}{weights}.bin`, `DMF1`), 쓴 글자 TTF(`written.ttf`),
 *   Rust 입력(`input_rust.bin`)을 쓴다(Mac에서 `ml/ondevice/compare_device.py`로 비교).
 */
class LiteRtDmActivity : ComponentActivity() {
    private companion object {
        const val TAG = "SongeulkkolDm"
    }

    private lateinit var log: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        log = TextView(this).apply { textSize = 14f; setPadding(32, 96, 32, 32) }
        setContentView(ScrollView(this).apply { addView(log) })
        val app = application as SongeulkkolApp
        val dir = File(filesDir, "dm")
        val weights = intent.getStringExtra("weights") ?: "_wfp16"
        val fp16 = intent.getBooleanExtra("fp16", true)
        val dump = intent.getBooleanExtra("dump", false)
        val inputFile = intent.getBooleanExtra("inputFile", false)
        val generator = DmFontGenerator(
            applicationContext,
            modelDir = if (intent.getBooleanExtra("files", false)) dir else null,
            weights = weights,
            fp16 = fp16,
            useGpu = intent.getBooleanExtra("gpu", true),
            makeInput = { ttf ->
                if (dump) {
                    dir.mkdirs()
                    File(dir, "written.ttf").writeBytes(ttf)
                    File(dir, "input_rust.bin").writeBytes(dmInput(ttf))
                }
                if (inputFile) File(dir, "dm_input.bin").readBytes() else dmInput(ttf)
            },
            log = ::say,
        )
        val started = System.nanoTime()
        val first = if (intent.getBooleanExtra("staged", true)) PreviewActivity.AI_SAMPLE.filter { it in '가'..'힣' }.toSet() else null
        fun phase(only: Set<Char>?, label: String, next: (() -> Unit)?) {
            app.ai.saveQueue.generateAi(
                "손글꼴 AI(LiteRT)",
                { ttf ->
                    generator.run(ttf, only).also { out ->
                        if (only == null && dump) File(dir, "out${if (fp16) "_f16" else ""}$weights.bin").writeBytes(out)
                    }
                },
            ) { result ->
                result
                    .onSuccess { font ->
                        val ai = font.ai!!
                        say("$label: 폰트 ${ai.mapped.length}자, 이번 ${"%.1f".format(ai.seconds)}초 = 생성 ${"%.1f".format(ai.requestSeconds)}초 + 윤곽·TTF ${"%.1f".format(ai.buildSeconds)}초, 시작부터 ${"%.1f".format((System.nanoTime() - started) / 1e9)}초")
                        app.preview = font.toPreview()
                        startActivity(
                            Intent(this, PreviewActivity::class.java)
                                .putExtra(PreviewActivity.EXTRA_FAMILY, "손글꼴 AI(LiteRT)")
                                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
                        )
                        next?.invoke()
                    }
                    .onFailure { say("실패: $it"); Log.e(TAG, "실패", it); generator.close() }
            }
        }
        if (first != null) phase(first, "1단계(예문 ${first.size}자)") { phase(null, "2단계(전체)", null) } else phase(null, "전체", null)
    }

    private fun say(line: String) {
        Log.i(TAG, line)
        runOnUiThread { log.append(line + "\n") }
    }
}
