import CaptureKit
import UIKit

/// 호스트 홈 화면: 내 글씨체 목록. 카드마다 그 글씨체로 이름과 예시 문장을 보여 준다(만든 폰트가 있을 때).
/// 새 글씨체는 점선 카드로 시작하고, 카드를 왼쪽으로 밀면 삭제한다.
final class HomeViewController: UIViewController {
    /// 코어 호출은 메인 스레드에서 하지 않는다. 생성 작업용 큐(DEBUG 스모크).
    private let generation = DispatchQueue(label: "app.songeulkkol.generation", qos: .userInitiated)

    private let header = Theme.label("", size: 16, color: Theme.sub)
    private let list = UIStackView()
    private let scroll = UIScrollView()
    #if DEBUG
        private let status = UILabel()
        private let preview = UILabel()
    #endif

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = Theme.bg
        list.axis = .vertical
        list.spacing = 16

        let title = Theme.label("손글꼴", size: 34, bold: true, serif: true)
        var rows: [UIView] = [title, header, list]
        #if DEBUG
            rows.append(debugControls())
        #endif
        let content = UIStackView(arrangedSubviews: rows)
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
        let total = SampleSpec.standard.count
        let status: UIView
        if f.isDone, let at = f.builtAt {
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
        let action = Theme.outlineButton(f.isDone ? "내보내기" : "이어 쓰기") { [weak self] in
            if f.isDone { self?.share(f) } else { self?.openWriting(f) }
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
        box.addGestureRecognizer(TapGesture { [weak self] in self?.openWriting(f) })
        return SwipeCardView(card: box) { [weak self] in self?.confirmDelete(f) }
    }

    private func newCard() -> UIView {
        let plus = Theme.label("+", size: 30, color: Theme.faint)
        let text = Theme.label("새 글씨체 만들기", size: 30, color: Theme.faint, bold: true, serif: true)
        let row = UIStackView(arrangedSubviews: [plus, text])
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

    private func openWriting(_ f: FontEntry) {
        guard let project = FontLibrary.shared.project(f.id) else { return }
        navigationController?.pushViewController(CaptureViewController(project: project, fontId: f.id), animated: true)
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

    #if DEBUG
        /// DEBUG 전용: Rust TTF 스모크.
        private func debugControls() -> UIView {
            status.numberOfLines = 0
            status.text = coreVersion()
            status.font = Theme.dodum(14)
            preview.text = "가"
            preview.font = .systemFont(ofSize: 96)
            preview.textAlignment = .center
            let smoke = Theme.outlineButton("스모크: Rust TTF로 ‘가’ 렌더링") { [weak self] in self?.runSmoke() }
            let stack = UIStackView(arrangedSubviews: [Theme.label("debug", size: 13, color: Theme.faint), status, smoke, preview])
            stack.axis = .vertical
            stack.spacing = 8
            return stack
        }

        private func runSmoke() {
            generation.async { [weak self] in
                let result = Result { try FontPreview.makeFont(data: try buildSmokeFont(), size: 96) }
                DispatchQueue.main.async {
                    switch result {
                    case let .success(font):
                        self?.preview.font = font
                        self?.status.text = "\(coreVersion())\n스모크 성공: 사각형이 보이면 FFI→TTF 경로 정상"
                    case let .failure(error):
                        self?.status.text = "스모크 실패: \(type(of: error))"
                    }
                }
            }
        }
    #endif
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
    override init(frame: CGRect) {
        super.init(frame: frame)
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
        border.path = UIBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), cornerRadius: 20).cgPath
    }
}
