import CoreGraphics
import Foundation
import PencilKit

/// 저장된 획을 현재 음절 칸에 맞춰 캔버스에 다시 그릴 `PKStroke`로 만든다.
///
/// PencilKit 원본을 우선 쓰고, 없으면 공통 획에서 재구성한다. 어느 쪽이든 저장 당시 칸 → 현재 칸으로
/// 옮기므로 화면 크기·회전이 바뀌어도 칸 안의 위치가 유지된다.
public enum StrokeRestorer {
    /// `ink`는 공통 획에서 재구성할 때만 쓴다. 원본은 저장된 잉크를 유지한다.
    public static func restore(_ saved: SavedStroke, into cellRect: CGRect, ink: PKInk) -> PKStroke? {
        let savedToCurrent = cellTransform(from: saved.stroke.canvasToCell, to: cellRect)
        if let data = nativeOriginal(saved), let pk = try? PKDrawing(data: data).strokes.first {
            var stroke = pk
            stroke.transform = pk.transform.concatenating(savedToCurrent)
            return stroke
        }
        return fromCommon(saved.stroke, savedToCurrent: savedToCurrent, width: saved.stroke.tool.nominalWidth * cellRect.width, ink: ink)
    }

    /// PencilKit이 만든 원본만 `PKDrawing`으로 읽는다. 다른 플랫폼 원본은 형식이 다르다.
    public static func nativeOriginal(_ saved: SavedStroke) -> Data? {
        saved.stroke.inputSource == .pencilKitStrokePath ? saved.nativeOriginal : nil
    }

    /// PencilKit `.pen`이 필압을 점 굵기(`size`)로 환산하는 비율. 실기기 Apple Pencil 측정(힘 0.3→4.2일 때 굵기 약 3.0→4.4)에 맞춘 근사다.
    /// 필압이 없는 점은 굵기를 바꾸지 않는다.
    private static let pressureWidthGain: CGFloat = 0.5

    /// 공통 획 → `PKStroke`. `StrokeConverter.convert`의 역변환이며 필압이 없으면 기본 force를 쓴다.
    /// 원본이 없어도 필압이 굵기에 남도록 점마다 `size`를 필압으로 키운다.
    private static func fromCommon(_ s: Stroke, savedToCurrent: CGAffineTransform, width: CGFloat, ink: PKInk) -> PKStroke? {
        guard !s.samples.isEmpty else { return nil }
        let points = s.samples.map { p in
            PKStrokePoint(
                location: CGPoint(x: p.x, y: p.y).applying(savedToCurrent),
                timeOffset: p.tMs / 1000,
                size: CGSize(width: width * (1 + pressureWidthGain * CGFloat(p.pressure ?? 0)), height: width * (1 + pressureWidthGain * CGFloat(p.pressure ?? 0))),
                opacity: 1,
                force: CGFloat(p.pressure ?? 0.25) * StrokeConverter.maxForce,
                azimuth: CGFloat(p.azimuthRad ?? 0),
                altitude: .pi / 2 - CGFloat(p.tiltRad ?? 0)
            )
        }
        return PKStroke(ink: ink, path: PKStrokePath(controlPoints: points, creationDate: Date()))
    }

    /// 저장 당시 칸 → 현재 칸. 현재 칸의 역변환은 `StrokeConverter.canvasToCell`에서 얻는다.
    private static func cellTransform(from savedCanvasToCell: Affine2D, to cellRect: CGRect) -> CGAffineTransform {
        cgTransform(savedCanvasToCell).concatenating(cgTransform(StrokeConverter.canvasToCell(cellRect)).inverted())
    }

    private static func cgTransform(_ m: Affine2D) -> CGAffineTransform {
        CGAffineTransform(a: m.a, b: m.b, c: m.c, d: m.d, tx: m.tx, ty: m.ty)
    }
}
