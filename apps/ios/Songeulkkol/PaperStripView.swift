import UIKit

/// 한 줄 원고지(시안 1c). 지금 쓸 글자가 늘 가운데 빨간 칸에 오고, 글자를 옮기면 줄이 옆으로 밀린다.
/// 보여 주기만 한다(누를 요소 없음). 쓴 글자는 진하게, 아직 안 쓴 글자는 흐리게, 마지막 글자 뒤는 빈칸이다.
/// 쓰기 영역은 이 줄이 아니라 아래 캔버스다. 글씨체는 아직 없으므로 UI 글꼴로 그린다. Android `PaperStrip`과 같다.
final class PaperStripView: UIView {
    private var chars: [String] = []
    private var written: Set<Int> = []
    private var index = 0
    /// 화면에 그리는 위치(애니메이션 중에는 소수).
    private var pos: CGFloat = 0
    private var link: CADisplayLink?
    private var from: CGFloat = 0
    private var startTime: CFTimeInterval = 0

    /// 한 줄에 보이는 칸 수.
    var visibleCells = 11

    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = .clear
        isUserInteractionEnabled = false
        contentMode = .redraw
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    deinit { link?.invalidate() }

    func show(chars: [String], written: Set<Int>, index: Int, animate: Bool) {
        self.chars = chars
        self.written = written
        let moved = index != self.index
        self.index = index
        if !moved {
            if link == nil { pos = CGFloat(index) }
            setNeedsDisplay()
            return
        }
        if animate {
            from = pos
            startTime = CACurrentMediaTime()
            link?.invalidate()
            link = CADisplayLink(target: self, selector: #selector(step))
            link?.add(to: .main, forMode: .common)
        } else {
            pos = CGFloat(index)
        }
        setNeedsDisplay()
    }

    @objc private func step() {
        let t = min(1, (CACurrentMediaTime() - startTime) / 0.38)
        let eased = 1 - pow(1 - t, 3)
        pos = from + (CGFloat(index) - from) * CGFloat(eased)
        if t >= 1 { link?.invalidate(); link = nil }
        setNeedsDisplay()
    }

    private var cell: CGFloat { min(54, bounds.width / CGFloat(visibleCells)) }

    override var intrinsicContentSize: CGSize { CGSize(width: UIView.noIntrinsicMetric, height: min(54, 594 / CGFloat(visibleCells)) + 20) }

    override func draw(_: CGRect) {
        guard let ctx = UIGraphicsGetCurrentContext() else { return }
        let c = cell
        let cx = bounds.midX
        let top = (bounds.height - c) / 2
        let half = visibleCells / 2 + 1
        for i in (Int(pos) - half - 1) ... (Int(pos) + half + 1) {
            let left = cx + (CGFloat(i) - pos) * c - c / 2
            let fade = 1 - min(1, abs(CGFloat(i) - pos) / (CGFloat(visibleCells) / 2 + 0.5)) * 0.85
            let rect = CGRect(x: left, y: top, width: c, height: c)
            ctx.setStrokeColor(Theme.accent.withAlphaComponent(0.45 * fade * (chars.indices.contains(i) ? 1 : 0.6)).cgColor)
            ctx.setLineWidth(0.5)
            ctx.stroke(rect)
            guard chars.indices.contains(i) else { continue }
            let isWritten = written.contains(i) && i != index
            let font = isWritten ? Theme.batang(c * 0.72) : Theme.dodum(c * 0.72)
            let alpha = isWritten ? fade : fade * (i == index ? 0.25 : 0.3)
            let text = NSAttributedString(string: chars[i], attributes: [.font: font, .foregroundColor: Theme.ink.withAlphaComponent(alpha)])
            let size = text.size()
            text.draw(at: CGPoint(x: rect.midX - size.width / 2, y: rect.midY - size.height / 2))
        }
        let mark = CGRect(x: cx - c / 2, y: top, width: c, height: c)
        ctx.setStrokeColor(Theme.accent.withAlphaComponent(0.15).cgColor)
        ctx.setLineWidth(4)
        ctx.stroke(mark)
        ctx.setStrokeColor(Theme.accent.cgColor)
        ctx.setLineWidth(2)
        ctx.stroke(mark)
    }
}
