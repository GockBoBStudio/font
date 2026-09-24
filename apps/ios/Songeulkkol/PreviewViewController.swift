import CaptureKit
import UIKit

/// 생성한 폰트 미리보기와 내보내기. 폰트는 앱 안에서만 쓰고 시스템에 등록하지 않는다(5단계 범위).
final class PreviewViewController: UIViewController {
    private let font: GeneratedFont
    private let family: String
    /// 공유용 임시 복사본. 저장소 파일은 다음 생성 때 지워지므로 직접 공유하지 않는다.
    private var exportURL: URL?

    init(font: GeneratedFont, family: String) {
        self.font = font
        self.family = family
        super.init(nibName: nil, bundle: nil)
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "미리보기"
        view.backgroundColor = .systemBackground
        navigationItem.rightBarButtonItem = UIBarButtonItem(
            title: "내보내기", primaryAction: UIAction { [weak self] _ in self?.export() }
        )

        let report = font.report
        let summary = Self.footnote("r\(font.revision) · 조합 \(report.mapped.count)자 · 비어 있는 자모 자리 \(report.missingSlotCount)개")

        let sample = UITextView()
        sample.text = report.mapped
        // 여러 줄을 입력해도 화면 밖으로 커지지 않게 높이를 고정하고 안에서 스크롤한다(커서가 보이게 유지됨).
        sample.isScrollEnabled = true
        sample.layer.borderColor = UIColor.separator.cgColor
        sample.layer.borderWidth = 1
        sample.layer.cornerRadius = 8
        do {
            sample.font = try FontPreview.makeFont(data: font.data, size: 96)
        } catch {
            summary.text = "폰트를 읽지 못했어요."
            summary.textColor = .systemRed
        }

        let hint = Self.footnote("직접 입력해 볼 수 있어요. 만들지 못한 글자는 시스템 글꼴로 보입니다.")

        let supplement = UILabel()
        supplement.numberOfLines = 0
        supplement.font = .preferredFont(forTextStyle: .body)
        if !report.supplement.isEmpty {
            let lines = report.supplement.map { "\($0.syllable) (\($0.groupLabel)) — \($0.slots.joined(separator: ", "))" }
            supplement.text = "더 쓸 글자 \(report.supplement.count)자\n" + lines.joined(separator: "\n")
        }
        let missing = UILabel()
        missing.numberOfLines = 0
        missing.font = .preferredFont(forTextStyle: .body)
        if !report.writtenUnmapped.isEmpty {
            let lines = report.writtenUnmapped.map { "\($0.syllable) — \($0.slots.joined(separator: ", ")) 없음" }
            missing.text = "만들지 못한 글자\n" + lines.joined(separator: "\n")
        }

        let stack = UIStackView(arrangedSubviews: [summary, sample, hint, supplement, missing])
        stack.axis = .vertical
        stack.spacing = 16
        // 만들지 못한 글자 목록이 길거나 키보드가 올라와도 모든 내용에 닿을 수 있게 스크롤 안에 둔다.
        let scroll = UIScrollView()
        scroll.keyboardDismissMode = .interactive
        for v in [scroll, stack] as [UIView] { v.translatesAutoresizingMaskIntoConstraints = false }
        view.addSubview(scroll)
        scroll.addSubview(stack)
        let content = scroll.contentLayoutGuide
        NSLayoutConstraint.activate([
            scroll.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            scroll.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            scroll.bottomAnchor.constraint(equalTo: view.keyboardLayoutGuide.topAnchor),

            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 24),
            stack.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -24),
            stack.leadingAnchor.constraint(equalTo: view.layoutMarginsGuide.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: view.layoutMarginsGuide.trailingAnchor),
            sample.heightAnchor.constraint(equalToConstant: 260),
        ])
    }

    private static func footnote(_ text: String) -> UILabel {
        let label = UILabel()
        label.numberOfLines = 0
        label.font = .preferredFont(forTextStyle: .footnote)
        label.textColor = .secondaryLabel
        label.text = text
        return label
    }

    override func viewDidDisappear(_ animated: Bool) {
        super.viewDidDisappear(animated)
        // 공유 시트가 떠 있는 동안에는 이 화면이 사라진 것이 아니다.
        guard isMovingFromParent, let exportURL else { return }
        try? FileManager.default.removeItem(at: exportURL)
    }

    private func export() {
        do {
            let url = try exportURL ?? writeExportCopy()
            exportURL = url
            let sheet = UIActivityViewController(activityItems: [url], applicationActivities: nil)
            sheet.popoverPresentationController?.barButtonItem = navigationItem.rightBarButtonItem
            present(sheet, animated: true)
        } catch {
            let alert = UIAlertController(title: nil, message: "파일을 준비하지 못했어요.", preferredStyle: .alert)
            alert.addAction(UIAlertAction(title: "확인", style: .cancel))
            present(alert, animated: true)
        }
    }

    /// 파일 이름에 리비전을 넣어 다시 만든 폰트와 구분한다. 이전 실행에서 남은 복사본은 먼저 비운다.
    private func writeExportCopy() throws -> URL {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("export", isDirectory: true)
        try? FileManager.default.removeItem(at: dir)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let name = family.replacingOccurrences(of: " ", with: "-")
        let url = dir.appendingPathComponent("\(name)-r\(font.revision).ttf")
        try font.data.write(to: url, options: .atomic)
        return url
    }
}
