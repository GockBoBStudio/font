import UIKit

/// 왼쪽으로 밀면 뒤의 「삭제」가 드러나는 카드(시안 1a). 가로로 끌 때만 제스처가 시작되므로 세로 스크롤은 그대로 동작한다.
final class SwipeCardView: UIView, UIGestureRecognizerDelegate {
    private static let openWidth: CGFloat = 128
    private let card: UIView
    private let onDelete: () -> Void
    private var cardLeading: NSLayoutConstraint!

    init(card: UIView, onDelete: @escaping () -> Void) {
        self.card = card
        self.onDelete = onDelete
        super.init(frame: .zero)
        clipsToBounds = true
        layer.cornerRadius = 20
        backgroundColor = Theme.accent
        let delete = UIButton(type: .custom, primaryAction: UIAction { [weak self] _ in self?.close(); self?.onDelete() })
        delete.setTitle("삭제", for: .normal)
        delete.setTitleColor(.white, for: .normal)
        delete.titleLabel?.font = Theme.dodum(18, bold: true)
        for v in [delete, card] as [UIView] {
            v.translatesAutoresizingMaskIntoConstraints = false
            addSubview(v)
        }
        cardLeading = card.leadingAnchor.constraint(equalTo: leadingAnchor)
        NSLayoutConstraint.activate([
            delete.trailingAnchor.constraint(equalTo: trailingAnchor),
            delete.topAnchor.constraint(equalTo: topAnchor),
            delete.bottomAnchor.constraint(equalTo: bottomAnchor),
            delete.widthAnchor.constraint(equalToConstant: 140),
            card.topAnchor.constraint(equalTo: topAnchor),
            card.bottomAnchor.constraint(equalTo: bottomAnchor),
            card.widthAnchor.constraint(equalTo: widthAnchor),
            cardLeading,
        ])
        let pan = UIPanGestureRecognizer(target: self, action: #selector(pan(_:)))
        pan.delegate = self
        addGestureRecognizer(pan)
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    func close() { move(to: 0) }

    private func move(to x: CGFloat) {
        cardLeading.constant = x
        UIView.animate(withDuration: 0.16) { self.layoutIfNeeded() }
    }

    @objc private func pan(_ g: UIPanGestureRecognizer) {
        switch g.state {
        case .changed:
            cardLeading.constant = min(0, max(-Self.openWidth, startX + g.translation(in: self).x))
            layoutIfNeeded()
        case .began:
            startX = cardLeading.constant
        case .ended, .cancelled:
            move(to: cardLeading.constant < -Self.openWidth / 2 ? -Self.openWidth : 0)
        default: break
        }
    }

    private var startX: CGFloat = 0

    override func gestureRecognizerShouldBegin(_ g: UIGestureRecognizer) -> Bool {
        guard let pan = g as? UIPanGestureRecognizer else { return super.gestureRecognizerShouldBegin(g) }
        let v = pan.velocity(in: self)
        return abs(v.x) > abs(v.y)
    }
}
