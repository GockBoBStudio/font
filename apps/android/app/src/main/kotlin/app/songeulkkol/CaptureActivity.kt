package app.songeulkkol

import android.os.Bundle
import android.view.Gravity
import android.widget.FrameLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.ink.authoring.InProgressStrokesView

/**
 * 독립 네이티브 작성 화면. 필기 중 입력·잉크 표시·역할 전환·실행 취소를 이 화면이 소유한다.
 *
 * 1단계에서 구현할 것:
 * - 펜 다운 시 표본 ID·역할·좌표 변환 고정, 확정 획만 [ink_contract.Stroke]로 변환
 * - 예측 샘플 제외, 취소 이벤트의 획 폐기
 * - 확정 획을 직렬 저장 큐로 넘겨 StoreHandle.apply 호출 (입력 콜백에서 동기 I/O 금지)
 */
class CaptureActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val ink = InProgressStrokesView(this)
        val hint = TextView(this).apply {
            text = "작성 화면 골격 — 입력 처리는 1단계에서 구현"
            gravity = Gravity.CENTER
        }
        setContentView(
            FrameLayout(this).apply {
                addView(ink)
                addView(hint)
            },
        )
    }
}
