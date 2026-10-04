import UIKit

/// 생성 중 전체 화면(시안 1f, Android `GeneratingOverlay`). 제목줄, 지금 단계의 진행률(큰 퍼센트·막대·남은 시간), 만들어지는 글자가
/// 채워지는 원고지, 단계 목록을 보여 준다. 퍼센트·막대는 지금 단계가 실제로 마친 일의 수만 쓴다(단계마다 일의 양이 달라 하나로 합치지
/// 않는다). 수를 모르는 단계는 퍼센트 없이 도는 고리만 보인다. 남은 시간은 그 단계의 지금까지 속도로 낸 어림이다.
final class GeneratingViewController: UIViewController {
    static let columns = 12
    static let rows = 5
    static let cellCount = columns * rows
    /// 막 시작한 단계는 속도를 믿을 수 없어 시간을 내지 않는다(초).
    private static let minSecondsForEta = 3.0

    private let titleText: String, heading: String, steps: [String], showGlyphs: Bool
    private var note: String
    private let noteLabel = Theme.label("", size: 16, color: Theme.sub)
    private let percent = Theme.label("", size: 84, color: Theme.accent, bold: true, serif: true)
    private let detail = Theme.label("", size: 16, color: Theme.sub)
    private let track = UIView(), fill = UIView()
    private var fillWidth: NSLayoutConstraint!
    private var cells: [UIImageView] = []
    private var filled = 0
    private var marks: [UIView] = []
    private var names: [UILabel] = []
    private(set) var stage = 0
    private var stageStarted = Date()

    init(title: String, heading: String, steps: [String], note: String, showGlyphs: Bool = true) {
        self.showGlyphs = showGlyphs
        titleText = title
        self.heading = heading
        self.steps = steps
        self.note = note
        super.init(nibName: nil, bundle: nil)
        modalPresentationStyle = .fullScreen
        isModalInPresentation = true
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = Theme.bg
        let toolbar = Theme.toolbar(left: [], right: [], center: Theme.label(titleText, size: 18, bold: true, serif: true))

        let headingLabel = Theme.label(heading, size: 36, bold: true, serif: true)
        noteLabel.text = note
        noteLabel.numberOfLines = 0
        let percentRow = UIStackView(arrangedSubviews: [percent, detail, UIView()])
        percentRow.alignment = .lastBaseline
        percentRow.spacing = 16

        track.backgroundColor = Theme.track
        track.layer.cornerRadius = 7
        track.clipsToBounds = true
        fill.backgroundColor = Theme.accent
        fill.translatesAutoresizingMaskIntoConstraints = false
        track.addSubview(fill)
        fillWidth = fill.widthAnchor.constraint(equalToConstant: 0)
        NSLayoutConstraint.activate([
            fill.leadingAnchor.constraint(equalTo: track.leadingAnchor), fill.topAnchor.constraint(equalTo: track.topAnchor),
            fill.bottomAnchor.constraint(equalTo: track.bottomAnchor), fillWidth, track.heightAnchor.constraint(equalToConstant: 14),
        ])

        let list = UIStackView(arrangedSubviews: steps.map { name in
            let mark = UIView()
            mark.translatesAutoresizingMaskIntoConstraints = false
            mark.widthAnchor.constraint(equalToConstant: 24).isActive = true
            mark.heightAnchor.constraint(equalToConstant: 24).isActive = true
            let label = Theme.label(name, size: 16)
            marks.append(mark)
            names.append(label)
            let row = UIStackView(arrangedSubviews: [mark, label])
            row.spacing = 12
            row.alignment = .center
            return row
        })
        list.axis = .vertical
        list.spacing = 14
        list.alignment = .leading

        // 글자를 새로 만들지 않는 단계(조합만 다시 하기)에는 원고지를 끈다.
        let paper = showGlyphs ? manuscript() : nil
        let content = UIStackView(arrangedSubviews: [headingLabel, noteLabel, percentRow, track] + [paper].compactMap { $0 } + [list])
        content.axis = .vertical
        content.spacing = 12
        content.setCustomSpacing(28, after: noteLabel)
        content.setCustomSpacing(8, after: percentRow)
        content.setCustomSpacing(40, after: track)
        if let paper { content.setCustomSpacing(40, after: paper) }
        let scroll = UIScrollView()
        for v in [toolbar, scroll, content] { v.translatesAutoresizingMaskIntoConstraints = false }
        view.addSubview(toolbar)
        view.addSubview(scroll)
        scroll.addSubview(content)
        let guide = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            toolbar.topAnchor.constraint(equalTo: guide.topAnchor), toolbar.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            toolbar.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            scroll.topAnchor.constraint(equalTo: toolbar.bottomAnchor), scroll.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: view.trailingAnchor), scroll.bottomAnchor.constraint(equalTo: view.bottomAnchor),
            content.topAnchor.constraint(equalTo: scroll.contentLayoutGuide.topAnchor, constant: 64),
            content.bottomAnchor.constraint(equalTo: scroll.contentLayoutGuide.bottomAnchor, constant: -32),
            content.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 64),
            content.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -64),
        ])
        UIApplication.shared.isIdleTimerDisabled = true
        render()
    }

    override func viewDidDisappear(_ animated: Bool) {
        super.viewDidDisappear(animated)
        UIApplication.shared.isIdleTimerDisabled = false
    }

    /// 만들어지는 글자를 채우는 원고지(12×5칸).
    private func manuscript() -> UIView {
        let cell = min(64, (UIScreen.main.bounds.width - 128 - 4) / CGFloat(Self.columns))
        let grid = UIStackView()
        grid.axis = .vertical
        grid.layer.borderWidth = 2
        grid.layer.borderColor = Theme.grid.cgColor
        for _ in 0 ..< Self.rows {
            let line = UIStackView()
            for _ in 0 ..< Self.columns {
                let v = UIImageView()
                v.contentMode = .scaleAspectFit
                v.layer.borderWidth = 0.5
                v.layer.borderColor = Theme.gridSoft.cgColor
                v.widthAnchor.constraint(equalToConstant: cell).isActive = true
                v.heightAnchor.constraint(equalToConstant: cell).isActive = true
                cells.append(v)
                line.addArrangedSubview(v)
            }
            grid.addArrangedSubview(line)
        }
        let wrap = UIStackView(arrangedSubviews: [grid, UIView()])
        return wrap
    }

    /// 만들어진 글자(회색조 128², 0 검정 잉크)를 앞 칸부터 채운다. 칸 수를 넘으면 무시한다.
    func addGlyph(_ gray: [UInt8]) {
        guard filled < cells.count, let image = Self.inkImage(gray) else { return }
        cells[filled].image = image
        cells[filled].backgroundColor = Theme.surface
        filled += 1
    }

    /// 흰 바탕·검은 획 이미지를 투명 바탕·잉크색 획으로 바꾼다(알파 = 255 − 밝기).
    private static func inkImage(_ gray: [UInt8]) -> UIImage? {
        let n = Int(Double(gray.count).squareRoot())
        guard n * n == gray.count else { return nil }
        var rgba = [UInt8](repeating: 0, count: gray.count * 4)
        var r: CGFloat = 0, g: CGFloat = 0, b: CGFloat = 0
        Theme.ink.getRed(&r, green: &g, blue: &b, alpha: nil)
        for i in 0 ..< gray.count {
            let a = UInt16(255 - gray[i])
            rgba[i * 4] = UInt8(UInt16(r * 255) * a / 255)
            rgba[i * 4 + 1] = UInt8(UInt16(g * 255) * a / 255)
            rgba[i * 4 + 2] = UInt8(UInt16(b * 255) * a / 255)
            rgba[i * 4 + 3] = UInt8(a)
        }
        guard let provider = CGDataProvider(data: Data(rgba) as CFData),
              let cg = CGImage(
                  width: n, height: n, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: n * 4, space: CGColorSpaceCreateDeviceRGB(),
                  bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue), provider: provider, decode: nil,
                  shouldInterpolate: true, intent: .defaultIntent
              ) else { return nil }
        return UIImage(cgImage: cg)
    }

    /// 제목 아래 안내 문장을 바꾼다(광고가 끝난 뒤 「광고는 끝났어요…」).
    func setNote(_ text: String) {
        note = text
        noteLabel.text = text
    }

    /// 지금 하는 단계(0부터). 앞 단계는 완료로 표시하고, 새 단계는 수를 모르는 상태로 시작한다.
    func setStage(_ index: Int) {
        stage = max(0, min(steps.count, index))
        stageStarted = Date()
        fillWidth.constant = 0
        percent.text = ""
        detail.text = ""
        render()
    }

    /// 지금 단계에서 `total` 중 `done`을 마쳤다.
    func setProgress(_ done: Int, _ total: Int) {
        guard total > 0 else { return }
        let shown = max(0, min(total, done))
        view.layoutIfNeeded()
        fillWidth.constant = track.bounds.width * CGFloat(shown) / CGFloat(total)
        percent.text = "\(shown * 100 / total)%"
        let seconds = Date().timeIntervalSince(stageStarted)
        let left = shown > 0 && seconds >= Self.minSecondsForEta ? Int(seconds * Double(total - shown) / Double(shown)) : nil
        detail.text = [left.map { "약 \($0)초 남음" }, "\(shown.formatted()) / \(total.formatted())자"].compactMap { $0 }.joined(separator: " · ")
    }

    private func render() {
        for (i, mark) in marks.enumerated() {
            mark.subviews.forEach { $0.removeFromSuperview() }
            mark.layer.sublayers?.forEach { $0.removeFromSuperlayer() }
            mark.layer.removeAllAnimations()
            mark.backgroundColor = .clear
            mark.layer.borderWidth = 0
            mark.layer.cornerRadius = 12
            let name = names[i]
            if i < stage {
                mark.backgroundColor = Theme.ok
                let check = Theme.label("✓", size: 13, color: .white)
                check.translatesAutoresizingMaskIntoConstraints = false
                mark.addSubview(check)
                NSLayoutConstraint.activate([check.centerXAnchor.constraint(equalTo: mark.centerXAnchor), check.centerYAnchor.constraint(equalTo: mark.centerYAnchor)])
                name.textColor = Theme.ink
                name.font = Theme.dodum(16)
            } else if i == stage {
                // 빈 부분이 한 구간 있는 고리가 돈다(시안).
                let ring = CAShapeLayer()
                ring.path = UIBezierPath(arcCenter: CGPoint(x: 12, y: 12), radius: 8.5, startAngle: -.pi / 2, endAngle: .pi, clockwise: true).cgPath
                ring.strokeColor = Theme.accent.cgColor
                ring.fillColor = nil
                ring.lineWidth = 3
                ring.lineCap = .round
                ring.frame = CGRect(x: 0, y: 0, width: 24, height: 24)
                mark.layer.addSublayer(ring)
                let spin = CABasicAnimation(keyPath: "transform.rotation.z")
                spin.fromValue = 0
                spin.toValue = 2 * Double.pi
                spin.duration = 0.9
                spin.repeatCount = .infinity
                ring.add(spin, forKey: "spin")
                name.textColor = Theme.ink
                name.font = Theme.dodum(16, bold: true)
            } else {
                mark.layer.borderWidth = 1
                mark.layer.borderColor = Theme.outline.cgColor
                name.textColor = Theme.faint
                name.font = Theme.dodum(16)
            }
        }
    }
}
