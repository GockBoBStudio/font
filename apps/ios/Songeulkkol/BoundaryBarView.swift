import CaptureKit
import UIKit

/// 경계 막대(JAMO_PIPELINE 4절). 현재 표본의 획 수만큼 칸을 두고 칸마다 획 번호를 역할 색으로 칠한다.
/// 역할 경계마다 손잡이가 있다(받침 있는 음절 2개, 없는 음절 1개). 손잡이 가까이에서 끌면 칸 경계에 붙어 움직이며
/// 규칙은 `grabHandle`·`dragBoundary`를 따른다. 손을 뗐을 때 경계가 바뀌었으면 `onBoundaries`로 알린다. Android `BoundaryBarView`와 같다.
final class BoundaryBarView: UIView {
    private static let barHeight: CGFloat = 44
    private static let handleWidth: CGFloat = 10
    /// 손잡이를 잡을 수 있는 최소 반경. 칸이 좁아도 손가락으로 잡힌다.
    private static let touchReach: CGFloat = 24
    private static let numberAttributes: [NSAttributedString.Key: Any] = [.font: UIFont.systemFont(ofSize: 14), .foregroundColor: UIColor.white]

    private let roleColors: [Role: UIColor]

    /// 세션이 보여 준 역할과 그 경계. 끌기를 취소하면 이 경계로 돌아간다.
    private var roles: [Role] = []
    private var shownFirst = 0
    private var shownSecond = 0
    private var ordered = true
    private var hasFinal = false
    private var uncertain = false
    /// 끄는 중인 손잡이 위치(앞에서부터 몇 획 뒤). 받침 없는 음절은 두 번째가 늘 획 수다. 칸 색은 이 경계를 따른다.
    private var first = 0
    private var second = 0
    private var dragging = 0

    /// 손을 뗀 뒤의 경계(`CaptureSession.setBoundaries`의 인자).
    var onBoundaries: ((_ first: Int, _ second: Int) -> Void)?

    /// 끄는 중에 펜이 닿아 막히면 손을 떼는 이벤트가 오지 않을 수 있다. 끌던 경계는 버리고 보여 준 역할로 돌아간다.
    /// 펜 다운·업마다 바뀌므로 다시 그리지 않고 투명도로만 흐리게 한다.
    var isEnabled = true {
        didSet {
            guard isEnabled != oldValue else { return }
            if !isEnabled, dragging != 0 { cancelDrag() }
            alpha = isEnabled ? 1 : 0.38
        }
    }

    init(roleColors: [Role: UIColor]) {
        self.roleColors = roleColors
        super.init(frame: .zero)
        backgroundColor = .clear
        contentMode = .redraw
        isMultipleTouchEnabled = false
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    override var intrinsicContentSize: CGSize { CGSize(width: UIView.noIntrinsicMetric, height: Self.barHeight) }

    /// 획 역할(확정 순서)을 보여 준다. `uncertain`이면 테두리로 확인을 권한다.
    /// 역할 순서가 섞여 있으면(단계 입력으로 복원) 경계로 나타낼 수 없으므로 칸마다 실제 역할 색만 칠하고 손잡이를 두지 않는다.
    func show(roles: [Role], hasFinal: Bool, uncertain: Bool) {
        self.roles = roles
        self.hasFinal = hasFinal
        self.uncertain = uncertain
        ordered = inOrder(roles)
        shownFirst = roles.filter { $0 == .l }.count
        shownSecond = shownFirst + roles.filter { $0 == .v }.count
        first = shownFirst
        second = shownSecond
        dragging = 0
        setNeedsDisplay()
    }

    /// 한 획뿐이면 초성밖에 될 수 없어 손잡이를 두지 않는다. 단계 입력으로 복원해 중간 역할이 빈 표본(`[초성][종성]`)도
    /// 막대가 놓일 수 없는 경계라 손잡이를 두지 않는다.
    private var hasHandles: Bool {
        roles.count >= 2 && ordered
            && validBoundaries(first: shownFirst, second: shownSecond, count: roles.count, hasFinal: hasFinal)
    }

    private var cellWidth: CGFloat { bounds.width / CGFloat(max(roles.count, 1)) }

    override func draw(_: CGRect) {
        let w = cellWidth
        let gap: CGFloat = 2
        let text = Self.numberAttributes
        for (i, role) in roles.enumerated() {
            let color = roleColors[ordered ? roleAt(i, first: first, second: second) : role] ?? .label
            let rect = CGRect(x: CGFloat(i) * w + gap, y: gap, width: w - 2 * gap, height: bounds.height - 2 * gap)
            color.setFill()
            UIBezierPath(roundedRect: rect, cornerRadius: 4).fill()
            let label = "\(i + 1)" as NSString
            let size = label.size(withAttributes: text)
            label.draw(at: CGPoint(x: rect.midX - size.width / 2, y: rect.midY - size.height / 2), withAttributes: text)
        }
        if hasHandles {
            handle(at: first)
            if hasFinal { handle(at: second) }
        }
        if uncertain, !roles.isEmpty {
            let path = UIBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), cornerRadius: 4)
            path.lineWidth = 2
            UIColor.systemOrange.setStroke()
            path.stroke()
        }
    }

    private func handle(at boundary: Int) {
        let x = CGFloat(boundary) * cellWidth
        let half = Self.handleWidth / 2
        UIColor.darkGray.setFill()
        UIBezierPath(roundedRect: CGRect(x: x - half, y: 0, width: Self.handleWidth, height: bounds.height), cornerRadius: half).fill()
    }

    override func touchesBegan(_ touches: Set<UITouch>, with _: UIEvent?) {
        guard isEnabled, hasHandles, let x = touches.first?.location(in: self).x else { return }
        // 손잡이 가까이에서 시작한 끌기만 받는다. 막대를 스치거나 칸을 눌러도 역할이 바뀌지 않게 한다.
        let reach = max(0.5, Self.touchReach / cellWidth)
        dragging = grabHandle(x: Double(x / cellWidth), reach: Double(reach), first: first, second: second, hasFinal: hasFinal)
    }

    override func touchesMoved(_ touches: Set<UITouch>, with _: UIEvent?) {
        guard dragging != 0, let x = touches.first?.location(in: self).x else { return }
        move(to: x)
    }

    override func touchesEnded(_ touches: Set<UITouch>, with _: UIEvent?) {
        guard dragging != 0, let x = touches.first?.location(in: self).x else { return }
        move(to: x)
        dragging = 0
        // 제자리에 놓으면 알리지 않는다. 알리면 세션이 모든 획의 역할을 고정한다.
        if first != shownFirst || second != shownSecond { onBoundaries?(first, second) }
    }

    override func touchesCancelled(_: Set<UITouch>, with _: UIEvent?) {
        if dragging != 0 { cancelDrag() }
    }

    private func cancelDrag() {
        show(roles: roles, hasFinal: hasFinal, uncertain: uncertain)
    }

    /// 끄는 손잡이를 `x`에 가까운 칸 경계로 옮긴다.
    private func move(to x: CGFloat) {
        let at = Int((x / cellWidth).rounded())
        (first, second) = dragBoundary(handle: dragging, at: at, first: first, second: second, count: roles.count)
        setNeedsDisplay()
    }
}
