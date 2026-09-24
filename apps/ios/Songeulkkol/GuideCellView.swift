import CoreText
import UIKit

/// 음절 칸과 흐린 안내 글자. 안내 글자는 자동 역할 나누기의 구역 표(`font_core::guide`)와 같은 글꼴이다.
/// 시스템 글꼴은 기기·사용자 설정마다 달라 구역과 어긋난다. Android `CaptureCanvasView`와 같은 배치다.
final class GuideCellView: UIView {
    /// 음절 칸 한 변의 실제 길이. 편하게 쓰는 손글씨 한 자는 공책 줄 간격(어른용 7~8mm) 정도의 정사각형이다.
    /// 화면에서는 그 크기로는 쓰기 어려워 두 배인 16mm로 둔다(Android와 같다).
    /// iPad는 물리 dpi를 알려 주지 않아 대부분 기종의 132pt/in으로 바꾼다. iPad mini(163pt/in)에서는 약 13mm가 된다.
    static let side: CGFloat = 16 / 25.4 * 132

    /// 기준선 위치(칸 위에서, 칸 한 변 비율). Noto 한글 em 상자 위 끝 880/1000(`EmBox::DEFAULT`, `scripts/gen_guide.py`).
    private static let ghostBaseline: CGFloat = 0.88

    /// 목록 음절만 남긴 Noto Sans KR 부분 글꼴(`scripts/gen_guide.py`가 만든 Android 자산을 번들에 함께 넣는다).
    private static let ghostFont: CTFontDescriptor? = {
        guard let url = Bundle.main.url(forResource: "NotoSansKR-guide", withExtension: "ttf"),
              let data = try? Data(contentsOf: url) else { return nil }
        return CTFontManagerCreateFontDescriptorFromData(data as CFData)
    }()

    /// 흐리게 보여 줄 안내 음절.
    var ghost: String? {
        didSet { setNeedsDisplay() }
    }

    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = .clear
        contentMode = .redraw
        isUserInteractionEnabled = false
        layer.borderColor = UIColor.separator.cgColor
        layer.borderWidth = 1
    }

    @available(*, unavailable)
    required init?(coder _: NSCoder) { fatalError("코드로만 만든다") }

    /// 칸 한 변을 1em으로, 가로 가운데·기준선 칸 위 0.88em에 그린다. 줄 상자가 아닌 기준선으로 맞추려고 Core Text로 직접 그린다.
    override func draw(_: CGRect) {
        guard let ghost, let descriptor = Self.ghostFont, let context = UIGraphicsGetCurrentContext() else { return }
        let side = bounds.width
        let font = CTFontCreateWithFontDescriptor(descriptor, side, nil)
        let text = NSAttributedString(string: ghost, attributes: [
            .init(kCTFontAttributeName as String): font,
            .init(kCTForegroundColorAttributeName as String): UIColor(white: 0, alpha: 24 / 255).cgColor,
        ])
        let line = CTLineCreateWithAttributedString(text)
        let width = CTLineGetTypographicBounds(line, nil, nil, nil)
        context.saveGState()
        // Core Text는 y 위 좌표계다.
        context.translateBy(x: 0, y: bounds.height)
        context.scaleBy(x: 1, y: -1)
        context.textPosition = CGPoint(x: (side - width) / 2, y: bounds.height - Self.ghostBaseline * side)
        CTLineDraw(line, context)
        context.restoreGState()
    }
}
