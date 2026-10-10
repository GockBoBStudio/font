import CaptureKit
import UIKit

/// 호스트 홈 화면: 내 글씨체 목록. 카드마다 그 글씨체로 이름과 예시 문장을 보여 준다(만든 폰트가 있을 때).
/// 새 글씨체는 점선 카드로 시작하고, 카드를 왼쪽으로 밀면 삭제한다.
final class HomeViewController: UIViewController {
    private let header = Theme.label("", size: 16, color: Theme.sub)
    private let list = UIStackView()
    private let scroll = UIScrollView()

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = Theme.bg
        list.axis = .vertical
        list.spacing = 16

        let title = Theme.label("손글꼴", size: 34, bold: true, serif: true)
        // 고지 화면은 제목 줄 오른쪽 글자 버튼으로 연다(누르는 요소는 화면 위쪽에만 둔다).
        let licenses = Theme.textButton("오픈소스 라이선스", color: Theme.sub) { [weak self] in
            self?.navigationController?.pushViewController(LicensesViewController(), animated: true)
        }
        let titleRow = UIStackView(arrangedSubviews: [title, UIView(), licenses])
        titleRow.alignment = .center
        let content = UIStackView(arrangedSubviews: [titleRow, header, list])
        content.axis = .vertical
        content.spacing = 6
        content.setCustomSpacing(24, after: header)
        content.translatesAutoresizingMaskIntoConstraints = false
        scroll.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(scroll)
        scroll.addSubview(content)
        let guide = scroll.contentLayoutGuide
        NSLayoutConstraint.activate([
            scroll.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            scroll.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            scroll.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            content.topAnchor.constraint(equalTo: guide.topAnchor, constant: 40),
            content.bottomAnchor.constraint(equalTo: guide.bottomAnchor, constant: -32),
            content.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 40),
            content.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -40),
        ])
    }

    override func viewWillAppear(_ animated: Bool) {
        super.viewWillAppear(animated)
        render()
    }

    private func render() {
        let fonts = FontLibrary.shared.all
        header.text = "내 글씨체 \(fonts.count)개"
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        for f in fonts { list.addArrangedSubview(card(f)) }
        list.addArrangedSubview(newCard())
    }

    private func card(_ f: FontEntry) -> UIView {
        let face = try? FileManager.default.contents(atPath: FontLibrary.shared.ttfURL(f.id).path).flatMap { try FontPreview.makeFont(data: $0, size: 48) }
        func own(_ text: String, _ size: CGFloat, _ color: UIColor, bold: Bool = false) -> UILabel {
            let l = Theme.label(text, size: size, color: color, bold: bold, serif: true)
            // 만든 글씨체가 있으면 그것으로, 없으면 바탕체.
            if let face { l.font = face.withSize(size) }
            return l
        }
        let name = own(f.name, 48, Theme.ink, bold: true)
        let sample = own("다람쥐 헌 쳇바퀴에 타고파", 26, UIColor(hex: 0x5A5047))
        let total = SampleSpec.aiReferences.count
        let status: UIView
        if let resume = Self.resumeLabel(f) {
            // 앱이 종료되기 전에 하던 일이 있으면 그것부터 보인다. 카드를 누르면 마지막 화면으로 간다.
            status = Theme.label(resume, size: 14, color: Theme.accent, bold: true)
        } else if f.isDone, let at = f.builtAt {
            let df = DateFormatter()
            df.locale = Locale(identifier: "ko_KR")
            df.dateFormat = "M월 d일"
            status = Theme.label("완성 · \(f.glyphs.formatted())자 · \(df.string(from: at))", size: 14, color: Theme.sub)
        } else {
            let text = Theme.label("작성 중 · \(f.written) / \(total)자", size: 14, color: Theme.sub)
            let track = UIView()
            track.backgroundColor = UIColor(hex: 0xE6DDCC)
            track.layer.cornerRadius = 3
            let fill = UIView()
            fill.backgroundColor = Theme.accent
            fill.layer.cornerRadius = 3
            fill.translatesAutoresizingMaskIntoConstraints = false
            track.addSubview(fill)
            NSLayoutConstraint.activate([
                fill.leadingAnchor.constraint(equalTo: track.leadingAnchor),
                fill.topAnchor.constraint(equalTo: track.topAnchor),
                fill.bottomAnchor.constraint(equalTo: track.bottomAnchor),
                fill.widthAnchor.constraint(equalTo: track.widthAnchor, multiplier: min(1, max(0.001, CGFloat(f.written) / CGFloat(total)))),
                track.widthAnchor.constraint(equalToConstant: 160),
                track.heightAnchor.constraint(equalToConstant: 6),
            ])
            let row = UIStackView(arrangedSubviews: [text, track])
            row.spacing = 12
            row.alignment = .center
            status = row
        }
        let texts = UIStackView(arrangedSubviews: [name, sample, status])
        texts.axis = .vertical
        texts.alignment = .leading
        texts.spacing = 4
        texts.setCustomSpacing(10, after: sample)
        let resuming = Self.resumeLabel(f) != nil
        let action = Theme.outlineButton(resuming ? "이어서 하기" : f.isDone ? "내보내기" : "이어 쓰기") { [weak self] in
            if !resuming, f.isDone { self?.share(f) } else { self?.openLast(f) }
        }
        let row = UIStackView(arrangedSubviews: [texts, action])
        row.alignment = .center
        row.spacing = 12
        row.isLayoutMarginsRelativeArrangement = true
        row.layoutMargins = UIEdgeInsets(top: 24, left: 28, bottom: 24, right: 28)
        let box = UIView()
        box.backgroundColor = Theme.surface
        box.layer.cornerRadius = 20
        box.layer.borderWidth = 1
        box.layer.borderColor = Theme.line.cgColor
        row.translatesAutoresizingMaskIntoConstraints = false
        box.addSubview(row)
        NSLayoutConstraint.activate([
            row.topAnchor.constraint(equalTo: box.topAnchor),
            row.bottomAnchor.constraint(equalTo: box.bottomAnchor),
            row.leadingAnchor.constraint(equalTo: box.leadingAnchor),
            row.trailingAnchor.constraint(equalTo: box.trailingAnchor),
        ])
        box.addGestureRecognizer(TapGesture { [weak self] in self?.openLast(f) })
        return SwipeCardView(card: box) { [weak self] in self?.confirmDelete(f) }
    }

    private func newCard() -> UIView {
        // 시안: 점선 원(44pt) 안의 「+」.
        let plus = Theme.label("+", size: 30, color: Theme.faint)
        plus.translatesAutoresizingMaskIntoConstraints = false
        let ring = DashedView(radius: 0)
        ring.addSubview(plus)
        NSLayoutConstraint.activate([
            ring.widthAnchor.constraint(equalToConstant: 44),
            ring.heightAnchor.constraint(equalToConstant: 44),
            plus.centerXAnchor.constraint(equalTo: ring.centerXAnchor),
            plus.centerYAnchor.constraint(equalTo: ring.centerYAnchor),
        ])
        let text = Theme.label("새 글씨체 만들기", size: 30, color: Theme.faint, bold: true, serif: true)
        let row = UIStackView(arrangedSubviews: [ring, text])
        row.spacing = 14
        row.alignment = .center
        row.translatesAutoresizingMaskIntoConstraints = false
        let box = DashedView()
        box.addSubview(row)
        NSLayoutConstraint.activate([
            row.centerXAnchor.constraint(equalTo: box.centerXAnchor),
            row.centerYAnchor.constraint(equalTo: box.centerYAnchor),
            box.heightAnchor.constraint(equalToConstant: 150),
        ])
        box.addGestureRecognizer(TapGesture { [weak self] in
            self?.navigationController?.pushViewController(NewFontViewController(), animated: true)
        })
        return box
    }

    /// 앱이 종료되기 전에 하던 일이 있으면 카드에 보일 한 줄. 없으면 nil.
    private static func resumeLabel(_ f: FontEntry) -> String? {
        switch Stage(rawValue: f.stage) {
        case .generating: "AI로 만드는 중 · 이어서 만들기"
        case .review: "검수 중 · 이어서 하기"
        case .fixing, .finishing: "다시 쓰기 \(f.fixCount)자 · 이어서 하기"
        default: nil
        }
    }

    /// 마지막으로 하던 화면으로 간다: 검수는 검수 화면, 생성·다시 쓰기는 작성 화면(거기서 이어 한다), 그 밖에는 완성·작성 화면.
    private func openLast(_ f: FontEntry) {
        switch Stage(rawValue: f.stage) {
        case .review:
            guard let project = FontLibrary.shared.project(f.id) else { return }
            navigationController?.pushViewController(ReviewViewController(resuming: project, family: f.name, fontId: f.id), animated: true)
        case .generating, .fixing, .finishing:
            openWriting(f)
        default:
            if f.isDone { openDone(f) } else { openWriting(f) }
        }
    }

    private func openWriting(_ f: FontEntry) {
        guard let project = FontLibrary.shared.project(f.id) else { return }
        navigationController?.pushViewController(CaptureViewController(project: project, fontId: f.id), animated: true)
    }

    private var opening = false

    /// 만든 글씨체를 연다: 저장해 둔 폰트와 요약이 있으면 다시 조합하지 않고 바로 연다. 요약이 생기기 전에 만든 글씨체는 이번에 한 번 조합해
    /// 저장하고, 다음부터는 바로 연다(AI 모델은 돌리지 않는다).
    private func openDone(_ f: FontEntry) {
        // 다시 맞추는 동안 같은 카드를 또 누르면 두 번 만들지 않게 한다.
        guard !opening else { return }
        if let saved = FontLibrary.shared.preview(f.id) { return showPreview(f, saved) }
        guard let project = FontLibrary.shared.project(f.id) else { return }
        opening = true
        project.restoreIfNeeded { [weak self] restored in
            guard case .success = restored else { self?.opening = false; return }
            project.saveQueue.rebuildComposed(family: f.name, render: InkBitmaps.render) { [weak self] result in
                guard let self else { return }
                self.opening = false
                switch result {
                case let .success(font): self.showPreview(f, FontLibrary.shared.saveBuilt(f.id, font, firstBuild: false))
                case .failure:
                    Theme.presentDialog(on: self, message: "글씨체를 열지 못했어요. 이어 쓰기로 열어 다시 만들어 주세요.", cancel: "닫기", confirm: "이어 쓰기") { [weak self] in self?.openWriting(f) }
                }
            }
        }
    }

    private func showPreview(_ f: FontEntry, _ info: PreviewInfo) {
        navigationController?.pushViewController(PreviewViewController(font: info, family: f.name, fontId: f.id), animated: true)
    }

    private func share(_ f: FontEntry) {
        let src = FontLibrary.shared.ttfURL(f.id)
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("export", isDirectory: true)
        try? FileManager.default.removeItem(at: dir)
        let url = dir.appendingPathComponent("\(FontLibrary.fileName(f.name)).ttf")
        do {
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            try FileManager.default.copyItem(at: src, to: url)
        } catch {
            Theme.presentDialog(on: self, message: "파일을 준비하지 못했어요.")
            return
        }
        let sheet = UIActivityViewController(activityItems: [url], applicationActivities: nil)
        sheet.popoverPresentationController?.sourceView = view
        sheet.popoverPresentationController?.sourceRect = CGRect(x: view.bounds.midX, y: 120, width: 1, height: 1)
        present(sheet, animated: true)
    }

    private func confirmDelete(_ f: FontEntry) {
        let alert = UIAlertController(title: "글씨체 삭제", message: "‘\(f.name)’의 쓴 글씨와 만든 폰트가 모두 지워져요. 되돌릴 수 없어요.", preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "취소", style: .cancel) { [weak self] _ in self?.render() })
        alert.addAction(UIAlertAction(title: "삭제", style: .destructive) { [weak self] _ in
            FontLibrary.shared.delete(f.id)
            self?.render()
        })
        present(alert, animated: true)
    }
}

/// 클로저를 받는 탭 제스처.
final class TapGesture: UITapGestureRecognizer {
    private let handler: () -> Void
    init(_ handler: @escaping () -> Void) {
        self.handler = handler
        super.init(target: nil, action: nil)
        addTarget(self, action: #selector(fire))
    }

    @objc private func fire() { handler() }
}

/// 점선 테두리 카드(‘새 글씨체 만들기’).
final class DashedView: UIView {
    private let border = CAShapeLayer()
    /// 둥근 정도. 0이면 한 변의 절반(원).
    private let radius: CGFloat

    init(radius: CGFloat = 20) {
        self.radius = radius
        super.init(frame: .zero)
        border.strokeColor = UIColor(hex: 0xCDC2AE).cgColor
        border.fillColor = nil
        border.lineWidth = 2
        border.lineDashPattern = [8, 6]
        layer.addSublayer(border)
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    override func layoutSubviews() {
        super.layoutSubviews()
        border.frame = bounds
        border.path = UIBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), cornerRadius: radius > 0 ? radius : min(bounds.width, bounds.height) / 2).cgPath
    }
}
