import CaptureKit
import UIKit

/// 호스트 홈 화면. 공통 UI 프레임워크는 입력 기준선 측정 후 정하므로(TODO 1단계) 지금은 UIKit만 쓴다.
final class HomeViewController: UIViewController {
    /// 코어 호출은 메인 스레드에서 하지 않는다. 생성 작업용 큐.
    private let generation = DispatchQueue(label: "app.songeulkkol.generation", qos: .userInitiated)

    private let project: CaptureProject
    /// DEBUG 빌드의 손글씨 실험 프로젝트. release에서는 없다.
    private let experiment: CaptureProject?
    private let status = UILabel()
    private let preview = UILabel()

    init(project: CaptureProject, experiment: CaptureProject?) {
        self.project = project
        self.experiment = experiment
        super.init(nibName: nil, bundle: nil)
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "손글꼴"
        view.backgroundColor = .systemBackground

        status.numberOfLines = 0
        status.text = coreVersion()
        preview.text = "가"
        preview.font = .systemFont(ofSize: 160)
        preview.textAlignment = .center

        let smoke = UIButton(configuration: .filled(), primaryAction: UIAction(title: "스모크: Rust TTF로 ‘가’ 렌더링") { [weak self] _ in
            self?.runSmoke()
        })
        let capture = UIButton(configuration: .bordered(), primaryAction: UIAction(title: "작성 화면 열기") { [weak self] _ in
            guard let self else { return }
            navigationController?.pushViewController(CaptureViewController(project: project), animated: true)
        })

        // 손글씨 실험 목록은 DEBUG 빌드에만 둔다(JAMO_PIPELINE 「손글씨 실험 절차」).
        let experimentButton = experiment.map { experiment in
            UIButton(configuration: .bordered(), primaryAction: UIAction(title: "실험 목록 열기") { [weak self] _ in
                self?.navigationController?.pushViewController(CaptureViewController(project: experiment), animated: true)
            })
        }

        let amount = UILabel()
        amount.text = sampleSummary()

        let stack = UIStackView(arrangedSubviews: [status, smoke, capture] + [experimentButton].compactMap { $0 } + [amount, preview])
        stack.axis = .vertical
        stack.spacing = 16
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 24),
            stack.leadingAnchor.constraint(equalTo: view.layoutMarginsGuide.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: view.layoutMarginsGuide.trailingAnchor),
        ])
    }

    private func runSmoke() {
        generation.async { [weak self] in
            let result = Result { try FontPreview.makeFont(data: try buildSmokeFont(), size: 160) }
            DispatchQueue.main.async { self?.showSmoke(result) }
        }
    }

    private func showSmoke(_ result: Result<UIFont, Error>) {
        switch result {
        case let .success(font):
            preview.font = font
            status.text = "\(coreVersion())\n스모크 성공: 사각형이 보이면 FFI→TTF 경로 정상"
        case let .failure(error):
            status.text = "스모크 실패: \(type(of: error))"
        }
    }
}
