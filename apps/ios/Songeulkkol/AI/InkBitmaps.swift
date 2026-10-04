import CaptureKit
import PencilKit
import UIKit

/// 저장된 획을 화면과 같은 PencilKit으로 음절 칸 [0,1]²과 그 둘레 여백의 비트맵(`frame`², 흰 바탕 검정 잉크 회색조)에 그린다
/// (Android `InkBitmaps`와 같다). 획이 칸 밖으로 나가도 잘리지 않게 여백을 두고, 해상도는 기기와 무관하게 고정이다.
enum InkBitmaps {
    /// Rust `dm_input::CELL_SIZE`·`MARGIN`·`FRAME_SIZE`와 같아야 한다.
    static let cell = 256
    static let margin = cell / 4
    static let frame = cell + 2 * margin

    /// `roles`에 든 역할의 획만 그려 회색조 바이트(행 우선, 0 검정)로 돌려준다. 그릴 획이 없으면 모두 흰색이다.
    static func render(_ saved: [SavedStroke], _ roles: Set<Role>) -> [UInt8] {
        // 칸을 프레임 안의 정사각형(margin 떨어진 cell×cell)으로 보고 저장된 획을 거기에 복원한다.
        let cellRect = CGRect(x: margin, y: margin, width: cell, height: cell)
        let ink = PKInk(.pen, color: .black)
        let strokes = saved.filter { roles.contains($0.stroke.role) }.compactMap { StrokeRestorer.restore($0, into: cellRect, ink: ink) }
        // 원본(PencilKit) 획은 저장된 잉크 색을 지니므로 검정으로 바꾼다.
        let black = strokes.map { s -> PKStroke in
            var s = s
            s.ink = PKInk(s.ink.inkType, color: .black)
            return s
        }
        let rect = CGRect(x: 0, y: 0, width: frame, height: frame)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        format.preferredRange = .standard
        let image = UIGraphicsImageRenderer(size: rect.size, format: format).image { ctx in
            UIColor.white.setFill()
            ctx.fill(rect)
            PKDrawing(strokes: black).image(from: rect, scale: 1).draw(in: rect)
        }
        return gray(image)
    }

    private static func gray(_ image: UIImage) -> [UInt8] {
        var pixels = [UInt8](repeating: 255, count: frame * frame)
        guard let cg = image.cgImage else { return pixels }
        pixels.withUnsafeMutableBytes { raw in
            guard let ctx = CGContext(
                data: raw.baseAddress, width: frame, height: frame, bitsPerComponent: 8, bytesPerRow: frame,
                space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue
            ) else { return }
            ctx.draw(cg, in: CGRect(x: 0, y: 0, width: frame, height: frame))
        }
        return pixels
    }
}
