import CaptureKit
import UIKit

/// 완성 화면: 만든 폰트로 예시 문장을 보고, 직접 써 보고, 내보낸다(Android `PreviewActivity`와 같은 구성).
/// 이미 저장돼 있으니 저장 버튼은 없다. 동작은 모두 위쪽 도구줄에 있다. 폰트는 앱 안에서만 쓰고 시스템에 등록하지 않는다.
final class PreviewViewController: UIViewController {
    /// 예시 글자 크기(작게·보통·크게, pt).
    private static let sizes: [CGFloat] = [32, 46, 62]
    static let sample = "다람쥐 헌 쳇바퀴에 타고파\n안녕하세요 반갑습니다\n오늘 날씨가 참 맑고 좋네요\n키스의 고유조건은 입술끼리 만나야 하고"

    private var font: GeneratedFont
    private var family: String
    private let fontId: String
    /// 공유용 임시 복사본. 저장소 파일은 다음 생성 때 지워지므로 직접 공유하지 않는다.
    private var exportURL: URL?
    private var sizeIndex = 1
    private let sampleView = UITextView()
    private let tryView = UITextView()
    private var userFont: UIFont?
    private var toggles: [UILabel] = []
    private var exportButton: UIButton?
    private var titleLabel: UILabel?

    init(font: GeneratedFont, family: String, fontId: String) {
        self.font = font
        self.family = family
        self.fontId = fontId
        super.init(nibName: nil, bundle: nil)
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = Theme.bg
        let report = font.report

        let back = Theme.outlineButton("‹ 홈") { [weak self] in self?.navigationController?.popToRootViewController(animated: true) }
        let name = FontLibrary.shared.entry(fontId)?.name ?? "미리보기"
        let (titleBox, title, sub) = Theme.titleBlock(title: name, sub: "✓ 저장됨 · \(report.mapped.count.formatted())자")
        sub.textColor = Theme.ok
        titleLabel = title
        // 제목을 누르면 이름을 바꾼다.
        titleBox.addGestureRecognizer(TapGesture { [weak self] in self?.renameFont() })
        let export = Theme.outlineButton("내보내기") { [weak self] in self?.showExportMenu() }
        exportButton = export
        let toolbar = Theme.toolbar(left: [back, titleBox], right: [export])

        var failure: String?
        do { userFont = try FontPreview.makeFont(data: font.data, size: 46) } catch { failure = "폰트를 읽지 못했어요." }

        sampleView.text = report.mapped
        sampleView.isEditable = false
        for v in [sampleView, tryView] {
            v.backgroundColor = Theme.surface
            v.textColor = Theme.ink
            v.layer.cornerRadius = 16
            v.layer.borderWidth = 1
            v.layer.borderColor = Theme.line.cgColor
            v.textContainerInset = UIEdgeInsets(top: 12, left: 28, bottom: 12, right: 28)
        }
        tryView.layer.borderWidth = 2
        tryView.layer.borderColor = Theme.ink.cgColor
        tryView.keyboardDismissMode = .interactive

        let toggle = sizeToggle()
        let heading = UIStackView(arrangedSubviews: [Theme.label("예시 문장", size: 20, bold: true, serif: true), UIView(), toggle])
        heading.alignment = .center

        let hint = Theme.label("만들지 못한 글자는 시스템 글꼴로 보여요.", size: 14, color: Theme.sub)
        let summary = Theme.label(failure ?? "r\(font.revision) · 조합 \(report.mapped.count)자 · 비어 있는 자모 자리 \(report.missingSlotCount)개", size: 13, color: failure == nil ? Theme.sub : .systemRed)
        summary.numberOfLines = 0

        func block(_ text: String?) -> UILabel? {
            guard let text else { return nil }
            let l = Theme.label(text, size: 16)
            l.numberOfLines = 0
            return l
        }
        let supplement = block(report.supplement.isEmpty ? nil : "더 쓸 글자 \(report.supplement.count)자\n" + report.supplement.map { "\($0.syllable) (\($0.groupLabel)) — \($0.slots.joined(separator: ", "))" }.joined(separator: "\n"))
        let missing = block(report.writtenUnmapped.isEmpty ? nil : "만들지 못한 글자\n" + report.writtenUnmapped.map { "\($0.syllable) — \($0.slots.joined(separator: ", ")) 없음" }.joined(separator: "\n"))

        let stack = UIStackView(arrangedSubviews: [heading, sampleView, Theme.label("직접 써 보기", size: 20, bold: true, serif: true), tryView, hint, summary] + [supplement, missing].compactMap { $0 })
        stack.axis = .vertical
        stack.spacing = 14
        stack.setCustomSpacing(28, after: sampleView)
        let scroll = UIScrollView()
        scroll.keyboardDismissMode = .interactive
        for v in [toolbar, scroll, stack] { v.translatesAutoresizingMaskIntoConstraints = false }
        view.addSubview(toolbar)
        view.addSubview(scroll)
        scroll.addSubview(stack)
        let content = scroll.contentLayoutGuide
        NSLayoutConstraint.activate([
            toolbar.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            toolbar.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            toolbar.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            scroll.topAnchor.constraint(equalTo: toolbar.bottomAnchor),
            scroll.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            scroll.bottomAnchor.constraint(equalTo: view.keyboardLayoutGuide.topAnchor),
            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 32),
            stack.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -32),
            stack.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 40),
            stack.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -40),
            sampleView.heightAnchor.constraint(equalToConstant: 260),
            tryView.heightAnchor.constraint(equalToConstant: 260),
        ])
        applySize()
    }

    /// 이름을 바꾼다. 폰트 안의 이름도 맞추려고 폰트를 다시 만들고, 끝나면 새 결과로 이 화면을 갱신한다(내보내기 복사본은 다시 만든다).
    private func renameFont() {
        guard let current = FontLibrary.shared.entry(fontId)?.name else { return }
        Theme.presentRename(on: self, current: current, maxLength: FontLibrary.maxName) { [weak self] name in
            guard let self else { return }
            titleLabel?.text = name
            family = name
            FontLibrary.shared.rename(fontId, to: name) { [weak self] rebuilt in
                guard let self else { return }
                // 다시 만들기가 실패하면 파일 이름은 새 이름이지만 폰트 안의 이름은 옛 이름이다. 알려 준다.
                guard let rebuilt else { return Theme.presentDialog(on: self, message: "이름은 바꿨지만 폰트 안의 이름은 다음에 만들 때 맞춰져요.") }
                font = rebuilt
                userFont = try? FontPreview.makeFont(data: rebuilt.data, size: 46)
                applySize()
                if let exportURL { try? FileManager.default.removeItem(at: exportURL) }
                exportURL = nil
            }
        }
    }

    private func sizeToggle() -> UIView {
        let row = UIStackView()
        row.layer.borderWidth = 1
        row.layer.borderColor = Theme.outline.cgColor
        row.layer.cornerRadius = 10
        row.clipsToBounds = true
        for (i, text) in ["작게", "보통", "크게"].enumerated() {
            let l = PaddedLabel()
            l.text = text
            l.font = Theme.dodum(15)
            l.textAlignment = .center
            l.isUserInteractionEnabled = true
            l.addGestureRecognizer(TapGesture { [weak self] in
                self?.sizeIndex = i
                self?.applySize()
            })
            toggles.append(l)
            row.addArrangedSubview(l)
        }
        return row
    }

    private func applySize() {
        let size = Self.sizes[sizeIndex]
        let face = userFont?.withSize(size)
        for v in [sampleView, tryView] { v.font = face ?? .systemFont(ofSize: size) }
        for (i, l) in toggles.enumerated() {
            l.textColor = i == sizeIndex ? .white : Theme.ink
            l.backgroundColor = i == sizeIndex ? Theme.ink : .clear
        }
    }

    override func viewDidDisappear(_ animated: Bool) {
        super.viewDidDisappear(animated)
        // 공유 시트가 떠 있는 동안에는 이 화면이 사라진 것이 아니다.
        guard isMovingFromParent, let exportURL else { return }
        try? FileManager.default.removeItem(at: exportURL)
    }

    /// 시안의 내보내기 메뉴. iOS는 파일 앱·공유 시트가 하나로 합쳐져 있어 「공유」 하나만 둔다.
    private func showExportMenu() {
        let sheet = UIAlertController(title: nil, message: nil, preferredStyle: .actionSheet)
        sheet.addAction(UIAlertAction(title: "TTF 파일 저장 · 다른 앱으로 보내기", style: .default) { [weak self] _ in self?.export() })
        sheet.addAction(UIAlertAction(title: "취소", style: .cancel))
        sheet.popoverPresentationController?.sourceView = exportButton
        sheet.popoverPresentationController?.sourceRect = exportButton?.bounds ?? .zero
        present(sheet, animated: true)
    }

    private func export() {
        do {
            let url = try exportURL ?? writeExportCopy()
            exportURL = url
            let sheet = UIActivityViewController(activityItems: [url], applicationActivities: nil)
            sheet.popoverPresentationController?.sourceView = exportButton
            sheet.popoverPresentationController?.sourceRect = exportButton?.bounds ?? .zero
            present(sheet, animated: true)
        } catch {
            Theme.presentDialog(on: self, message: "파일을 준비하지 못했어요.")
        }
    }

    /// 파일 이름에 리비전을 넣어 다시 만든 폰트와 구분한다. 이전 실행에서 남은 복사본은 먼저 비운다.
    private func writeExportCopy() throws -> URL {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("export", isDirectory: true)
        try? FileManager.default.removeItem(at: dir)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let name = FontLibrary.fileName(family)
        let url = dir.appendingPathComponent("\(name)-r\(font.revision).ttf")
        try font.data.write(to: url, options: .atomic)
        return url
    }
}

/// 좌우 여백이 있는 라벨(크기 토글용).
final class PaddedLabel: UILabel {
    override var intrinsicContentSize: CGSize {
        let s = super.intrinsicContentSize
        return CGSize(width: s.width + 32, height: s.height + 20)
    }
}
