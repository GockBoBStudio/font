import UIKit

/// 개편 시안(손글꼴 UIUX)의 색·글꼴·공용 뷰. Android `ui/Theme.kt`와 같은 값이다.
/// 규칙: 누를 수 있는 요소는 화면 위쪽 도구줄에만 둔다(아래쪽은 펜을 쥔 손바닥이 닿는다).
enum Theme {
    static let bg = UIColor(hex: 0xF4EEE2)
    static let surface = UIColor(hex: 0xFBF8F1)
    static let line = UIColor(hex: 0xDDD2BF)
    static let outline = UIColor(hex: 0xCFC3AE)
    static let accent = UIColor(hex: 0xB23A26)
    static let ink = UIColor(hex: 0x2A2520)
    static let sub = UIColor(hex: 0x6B6157)
    static let faint = UIColor(hex: 0x8A7F72)
    static let ok = UIColor(hex: 0x3C8A55)
    static let track = UIColor(hex: 0xE6DDCC)
    static let selectedBg = UIColor(hex: 0xF3DDD5)
    /// 원고지 칸 선(강조색 반투명).
    static let grid = UIColor(hex: 0xB23A26, alpha: 0.45)
    static let gridSoft = UIColor(hex: 0xB23A26, alpha: 0.30)

    /// 초·중·종성 역할 색(시안).
    static let roleL = UIColor(hex: 0x2F6DB5)
    static let roleV = UIColor(hex: 0xC2412D)
    static let roleT = UIColor(hex: 0x3C8A55)

    /// 바탕체(제목)와 돋움(본문). 번들 글꼴(Gowun, OFL)을 못 찾으면 시스템 글꼴로 대신한다.
    static func batang(_ size: CGFloat, bold: Bool = true) -> UIFont {
        UIFont(name: bold ? "GowunBatang-Bold" : "GowunBatang-Regular", size: size) ?? .systemFont(ofSize: size, weight: bold ? .bold : .regular)
    }

    static func dodum(_ size: CGFloat, bold: Bool = false) -> UIFont {
        guard let base = UIFont(name: "GowunDodum-Regular", size: size) else { return .systemFont(ofSize: size, weight: bold ? .bold : .regular) }
        // 돋움에는 굵은 글꼴이 없어 굵게는 시스템이 만든다.
        return bold ? (base.fontDescriptor.withSymbolicTraits(.traitBold).map { UIFont(descriptor: $0, size: size) } ?? base) : base
    }

    static func label(_ text: String, size: CGFloat = 16, color: UIColor = ink, bold: Bool = false, serif: Bool = false) -> UILabel {
        let l = UILabel()
        l.text = text
        l.textColor = color
        l.font = serif ? batang(size, bold: bold) : dodum(size, bold: bold)
        return l
    }

    /// 흰 바탕 외곽선 버튼(보조 동작). 높이 48.
    static func outlineButton(_ title: String, size: CGFloat = 16, height: CGFloat = 48, action: @escaping () -> Void) -> UIButton {
        let b = UIButton(type: .custom, primaryAction: UIAction { _ in action() })
        b.setTitle(title, for: .normal)
        b.setTitleColor(ink, for: .normal)
        b.setTitleColor(ink.withAlphaComponent(0.4), for: .disabled)
        b.titleLabel?.font = dodum(size)
        b.titleLabel?.numberOfLines = 0
        b.titleLabel?.textAlignment = .center
        b.backgroundColor = surface
        b.layer.cornerRadius = 12
        b.layer.borderWidth = 1
        b.layer.borderColor = outline.cgColor
        b.contentEdgeInsets = UIEdgeInsets(top: 0, left: 16, bottom: 0, right: 16)
        b.heightAnchor.constraint(equalToConstant: height).isActive = true
        return b
    }

    /// 강조색 채움 버튼(화면의 주 동작, 도구줄 오른쪽 끝).
    static func primaryButton(_ title: String, size: CGFloat = 16, height: CGFloat = 48, action: @escaping () -> Void) -> UIButton {
        let b = outlineButton(title, size: size, height: height, action: action)
        b.setTitleColor(.white, for: .normal)
        b.setTitleColor(UIColor.white.withAlphaComponent(0.6), for: .disabled)
        b.titleLabel?.font = dodum(size, bold: true)
        b.backgroundColor = accent
        b.layer.borderWidth = 0
        b.contentEdgeInsets = UIEdgeInsets(top: 0, left: 22, bottom: 0, right: 22)
        return b
    }

    /// 글자 하나를 담는 정사각 버튼(‹, −, + 등).
    static func squareButton(_ glyph: String, side: CGFloat = 48, size: CGFloat = 20, action: @escaping () -> Void) -> UIButton {
        let b = outlineButton(glyph, size: size, height: side, action: action)
        b.contentEdgeInsets = .zero
        b.widthAnchor.constraint(equalToConstant: side).isActive = true
        return b
    }

    /// 글자만 있는 버튼(‘모두 해제’ 같은 보조 동작).
    static func textButton(_ title: String, color: UIColor = accent, action: @escaping () -> Void) -> UIButton {
        let b = UIButton(type: .custom, primaryAction: UIAction { _ in action() })
        b.setTitle(title, for: .normal)
        b.setTitleColor(color, for: .normal)
        b.titleLabel?.font = dodum(15)
        b.heightAnchor.constraint(equalToConstant: 44).isActive = true
        return b
    }

    /// 비활성 버튼은 흐리게 보인다(모든 버튼이 같은 규칙).
    static func setEnabled(_ b: UIButton, _ enabled: Bool) {
        b.isEnabled = enabled
        b.alpha = enabled ? 1 : 0.4
    }

    /// 위쪽 도구줄: 앞쪽 `left`, 가운데 남는 폭, 뒤쪽 `right`. 높이는 `height`, 아래에 구분선.
    static func toolbar(left: [UIView], right: [UIView], center: UIView? = nil, height: CGFloat = 72) -> UIView {
        let bar = UIView()
        bar.backgroundColor = surface
        // 가운데 뷰가 있으면 버튼 사이 남는 폭의 가운데에 둔다(제목 정렬).
        let middle = UIView()
        if let center {
            center.translatesAutoresizingMaskIntoConstraints = false
            middle.addSubview(center)
            NSLayoutConstraint.activate([center.centerXAnchor.constraint(equalTo: middle.centerXAnchor), center.centerYAnchor.constraint(equalTo: middle.centerYAnchor)])
        }
        let stack = UIStackView(arrangedSubviews: left + [middle] + right)
        stack.axis = .horizontal
        stack.alignment = .center
        stack.spacing = 10
        stack.translatesAutoresizingMaskIntoConstraints = false
        let divider = UIView()
        divider.backgroundColor = line
        divider.translatesAutoresizingMaskIntoConstraints = false
        bar.addSubview(stack)
        bar.addSubview(divider)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: bar.leadingAnchor, constant: 20),
            stack.trailingAnchor.constraint(equalTo: bar.trailingAnchor, constant: -20),
            stack.topAnchor.constraint(equalTo: bar.topAnchor),
            stack.bottomAnchor.constraint(equalTo: bar.bottomAnchor),
            divider.leadingAnchor.constraint(equalTo: bar.leadingAnchor),
            divider.trailingAnchor.constraint(equalTo: bar.trailingAnchor),
            divider.bottomAnchor.constraint(equalTo: bar.bottomAnchor),
            divider.heightAnchor.constraint(equalToConstant: 1),
            bar.heightAnchor.constraint(equalToConstant: height),
        ])
        return bar
    }

    /// 제목(바탕체)과 부제를 세로로 묶는다.
    static func titleBlock(title: String, sub: String = "") -> (UIStackView, UILabel, UILabel) {
        let t = label(title, size: 17, bold: true, serif: true)
        let s = label(sub, size: 13, color: Theme.sub)
        let box = UIStackView(arrangedSubviews: [t, s])
        box.axis = .vertical
        box.spacing = 2
        return (box, t, s)
    }

    /// 글씨체 이름 입력 대화상자. 비어 있거나 그대로면 `onDone`을 부르지 않는다.
    static func presentRename(on host: UIViewController, current: String, maxLength: Int, onDone: @escaping (String) -> Void) {
        let alert = UIAlertController(title: "글씨체 이름", message: nil, preferredStyle: .alert)
        alert.addTextField { field in
            field.text = current
            field.font = batang(20)
            field.clearButtonMode = .whileEditing
        }
        alert.addAction(UIAlertAction(title: "취소", style: .cancel))
        alert.addAction(UIAlertAction(title: "바꾸기", style: .default) { _ in
            let name = String((alert.textFields?.first?.text ?? "").trimmingCharacters(in: .whitespaces).prefix(maxLength))
            if !name.isEmpty, name != current { onDone(name) }
        })
        host.present(alert, animated: true)
    }

    /// 시안의 대화상자: 화면 위쪽에 띄운다(펜을 쥔 손이 아래쪽에 닿으므로 버튼도 위쪽에 둔다). `extra`는 본문 아래에 넣는 뷰(단계 카드 등).
    /// `positive`가 `nil`이면 확인 버튼 하나만 둔다.
    static func presentTopDialog(
        on host: UIViewController, title: String? = nil, message: String, extra: UIView? = nil,
        negative: String? = nil, positive: String = "확인", onPositive: @escaping () -> Void = {}
    ) {
        let dialog = TopDialogViewController(title: title, message: message, extra: extra, negative: negative, positive: positive, onPositive: onPositive)
        (host.presentedViewController ?? host).present(dialog, animated: true)
    }

    /// 위쪽에 띄우는 대화상자(시안). 확인 버튼 하나이거나 취소/확인 둘이다.
    static func presentDialog(
        on host: UIViewController, title: String? = nil, message: String, cancel: String? = nil, confirm: String = "확인",
        onConfirm: @escaping () -> Void = {}
    ) {
        let alert = UIAlertController(title: title, message: message, preferredStyle: .alert)
        if let cancel { alert.addAction(UIAlertAction(title: cancel, style: .cancel)) }
        alert.addAction(UIAlertAction(title: confirm, style: cancel == nil ? .cancel : .default) { _ in onConfirm() })
        host.present(alert, animated: true)
    }
}

extension UIColor {
    convenience init(hex: UInt32, alpha: CGFloat = 1) {
        self.init(
            red: CGFloat((hex >> 16) & 0xFF) / 255, green: CGFloat((hex >> 8) & 0xFF) / 255, blue: CGFloat(hex & 0xFF) / 255, alpha: alpha
        )
    }
}

/// 위쪽 대화상자(`Theme.presentTopDialog`, Android `showTopDialog`와 같다). 어두운 막 위에 폭 600(작은 화면은 가장자리 16 여백)의 카드를 띄운다.
final class TopDialogViewController: UIViewController {
    private let dialogTitle: String?, message: String, extra: UIView?, negative: String?, positive: String, onPositive: () -> Void

    init(title: String?, message: String, extra: UIView?, negative: String?, positive: String, onPositive: @escaping () -> Void) {
        dialogTitle = title
        self.message = message
        self.extra = extra
        self.negative = negative
        self.positive = positive
        self.onPositive = onPositive
        super.init(nibName: nil, bundle: nil)
        modalPresentationStyle = .overFullScreen
        modalTransitionStyle = .crossDissolve
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(hex: 0x2A2520, alpha: 0.45)
        var rows: [UIView] = []
        if let dialogTitle { rows.append(Theme.label(dialogTitle, size: 22, bold: true, serif: true)) }
        if !message.isEmpty {
            let l = Theme.label(message, size: 16, color: Theme.sub)
            l.numberOfLines = 0
            rows.append(l)
        }
        if let extra { rows.append(extra) }
        var buttons: [UIView] = [UIView()]
        if let negative { buttons.append(Theme.outlineButton(negative, height: 52) { [weak self] in self?.dismiss(animated: true) }) }
        buttons.append(Theme.primaryButton(positive, height: 52) { [weak self] in
            guard let self else { return }
            dismiss(animated: true) { self.onPositive() }
        })
        let buttonRow = UIStackView(arrangedSubviews: buttons)
        buttonRow.spacing = 10
        rows.append(buttonRow)
        let stack = UIStackView(arrangedSubviews: rows)
        stack.axis = .vertical
        stack.spacing = 20
        if dialogTitle != nil { stack.setCustomSpacing(10, after: rows[0]) }
        stack.translatesAutoresizingMaskIntoConstraints = false
        let panel = UIView()
        panel.backgroundColor = Theme.surface
        panel.layer.cornerRadius = 24
        panel.translatesAutoresizingMaskIntoConstraints = false
        panel.addSubview(stack)
        view.addSubview(panel)
        let width = panel.widthAnchor.constraint(equalToConstant: 600)
        width.priority = .defaultHigh
        NSLayoutConstraint.activate([
            panel.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 72),
            panel.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            width,
            panel.leadingAnchor.constraint(greaterThanOrEqualTo: view.leadingAnchor, constant: 16),
            panel.trailingAnchor.constraint(lessThanOrEqualTo: view.trailingAnchor, constant: -16),
            stack.topAnchor.constraint(equalTo: panel.topAnchor, constant: 28),
            stack.leadingAnchor.constraint(equalTo: panel.leadingAnchor, constant: 28),
            stack.trailingAnchor.constraint(equalTo: panel.trailingAnchor, constant: -28),
            stack.bottomAnchor.constraint(equalTo: panel.bottomAnchor, constant: -20),
        ])
    }
}
