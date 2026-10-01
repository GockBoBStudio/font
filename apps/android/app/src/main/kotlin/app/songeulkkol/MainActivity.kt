package app.songeulkkol

import android.content.Intent
import android.content.pm.ApplicationInfo
import android.graphics.Typeface
import android.os.Bundle
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import app.songeulkkol.capture.SampleSpec
import java.io.File
import java.util.concurrent.Executors
import uniffi.mobile_bridge.buildSmokeFont
import uniffi.mobile_bridge.coreVersion

/**
 * 호스트 홈 화면. 공통 UI 프레임워크는 입력 기준선 측정 후 정하므로(TODO 1단계) 지금은 네이티브 뷰만 쓴다.
 * 내비게이션은 호스트가 소유하고, 이후 Flutter add-to-app 화면도 이 호스트에서 연다.
 */
class MainActivity : ComponentActivity() {
    // 코어 호출은 메인 스레드에서 하지 않는다. 생성 작업용 큐.
    private val generation = Executors.newSingleThreadExecutor()

    private lateinit var status: TextView
    private lateinit var preview: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        status = TextView(this).apply { textSize = 16f }
        preview = TextView(this).apply {
            text = "가"
            textSize = 96f
            gravity = Gravity.CENTER
        }
        val smoke = Button(this).apply {
            text = "스모크: Rust TTF로 ‘가’ 렌더링"
            setOnClickListener { runSmoke() }
        }
        fun openCapture(kind: SongeulkkolApp.Kind) =
            startActivity(Intent(this, CaptureActivity::class.java).putExtra(SongeulkkolApp.EXTRA_PROJECT, kind.name))
        val capture = Button(this).apply {
            text = "작성 화면 열기"
            setOnClickListener { openCapture(SongeulkkolApp.Kind.AI) }
        }
        // 규칙 기반 236자(비교용)와 손글씨 실험 목록은 debug 빌드에만 둔다(JAMO_PIPELINE 「손글씨 실험 절차」).
        val debugOnly = if (applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE == 0) {
            emptyList()
        } else {
            listOf(
                Button(this).apply {
                    text = "규칙 기반 236자 열기"
                    setOnClickListener { openCapture(SongeulkkolApp.Kind.RULE) }
                },
                Button(this).apply {
                    text = "실험 목록 열기"
                    setOnClickListener { openCapture(SongeulkkolApp.Kind.EXPERIMENT) }
                },
            )
        }
        val amount = TextView(this).apply {
            text = "기본으로 ${SampleSpec.aiReferences.size}자를 쓰면 AI가 나머지 글자를 만들어요(휴대폰 안에서 생성). " +
                "AI가 믿지 못한 글자는 미리보기에서 더 써 달라고 요청해요."
        }
        setContentView(
            LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(48, 96, 48, 48)
                addView(status)
                addView(smoke)
                addView(capture)
                debugOnly.forEach(::addView)
                addView(amount)
                addView(preview)
            },
        )
        status.text = coreVersion()
    }

    private fun runSmoke() {
        generation.execute {
            val result = runCatching {
                val file = File(cacheDir, "smoke.ttf")
                file.writeBytes(buildSmokeFont())
                Typeface.createFromFile(file)
            }
            runOnUiThread {
                result
                    .onSuccess {
                        preview.typeface = it
                        status.text = "${coreVersion()}\n스모크 성공: 사각형이 보이면 FFI→TTF 경로 정상"
                    }
                    .onFailure { status.text = "스모크 실패: ${it.javaClass.simpleName}" }
            }
        }
    }

    override fun onDestroy() {
        generation.shutdown()
        super.onDestroy()
    }
}
