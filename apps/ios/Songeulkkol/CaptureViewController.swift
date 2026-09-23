import PencilKit
import UIKit

/// 독립 네이티브 작성 화면. 필기 중 입력·잉크 표시·역할 전환·실행 취소를 이 화면이 소유한다.
///
/// 1단계에서 구현할 것:
/// - 펜 다운 시 표본 ID·역할·좌표 변환 고정, 확정 획만 `Stroke`로 변환(`PKStrokePath` 출처 기록)
/// - 예측 샘플 제외, 취소 이벤트의 획 폐기, 확대·회전 잠금
/// - 확정 획을 직렬 저장 큐로 넘겨 `StoreHandle.apply` 호출(입력 콜백에서 동기 I/O 금지)
final class CaptureViewController: UIViewController {
    private let canvas = PKCanvasView()

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "작성"
        view.backgroundColor = .systemBackground

        canvas.drawingPolicy = .pencilOnly
        canvas.tool = PKInkingTool(.monoline, color: .label, width: 6)
        canvas.isScrollEnabled = false
        canvas.backgroundColor = .clear
        canvas.frame = view.bounds
        canvas.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(canvas)
    }
}
