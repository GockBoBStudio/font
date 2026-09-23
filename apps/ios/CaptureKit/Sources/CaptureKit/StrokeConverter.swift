@_exported import MobileBridge
import CoreGraphics
import Foundation
import PencilKit

/// 펜 다운 시점에 고정하는 획 문맥. 획 진행 중 역할이 바뀌어도 이 값으로 변환한다.
public struct StrokeContext: Equatable {
    public let sampleId: String
    public let role: Role
    public let syllable: UInt32
    public let layout: SyllableLayout
    /// 음절 칸의 캔버스 좌표. 확대·스크롤을 잠가 두므로 획 동안 바뀌지 않는다.
    public let cellRect: CGRect
    /// 잉크 도구 폭(캔버스 좌표).
    public let toolWidth: CGFloat

    public init(sampleId: String, role: Role, syllable: UInt32, layout: SyllableLayout, cellRect: CGRect, toolWidth: CGFloat) {
        self.sampleId = sampleId
        self.role = role
        self.syllable = syllable
        self.layout = layout
        self.cellRect = cellRect
        self.toolWidth = toolWidth
    }
}

/// `PKStroke` → 공통 `Stroke` 변환.
///
/// - 샘플은 `PKStrokePath`의 제어점이다. PencilKit이 가공한 경로이며 센서 원시값이 아니므로
///   출처를 `pencilKitStrokePath`로 기록한다. 보간점은 만들지 않는다.
/// - `PKDrawing`에는 확정된 획만 들어오므로 예측 샘플은 포함되지 않는다.
/// - 취소된 획은 drawing에 추가되지 않으므로 이 변환을 거치지 않는다.
public enum StrokeConverter {
    public static let brushId = "pk-monoline"
    public static let brushVersion: UInt32 = 1

    /// Apple Pencil의 `UITouch.maximumPossibleForce`(≈ 4.17)를 기준으로 한 **잠정값**.
    /// TODO: iPad 실기기에서 PKStrokePoint.force 최댓값을 확인해 보정한다.
    public static let maxForce: CGFloat = 480.0 / 115.2

    public static func convert(_ stroke: PKStroke, context: StrokeContext, strokeId: String, order: UInt32) -> Stroke {
        let points = Array(stroke.path)
        // 모든 점의 force가 0이면 필압 미지원 입력이다. 0으로 위조하지 않고 없음으로 둔다.
        let hasForce = points.contains { $0.force > 0 }
        let samples = points.map { p -> InkSample in
            let location = p.location.applying(stroke.transform)
            return InkSample(
                x: Double(location.x),
                y: Double(location.y),
                tMs: p.timeOffset * 1000,
                pressure: hasForce ? Float(min(max(p.force / maxForce, 0), 1)) : nil,
                tiltRad: Float(CGFloat.pi / 2 - p.altitude),
                azimuthRad: Float(p.azimuth)
            )
        }
        return Stroke(
            schemaVersion: schemaVersion(),
            strokeId: strokeId,
            sampleId: context.sampleId,
            role: context.role,
            syllable: context.syllable,
            layout: context.layout,
            order: order,
            coordSpace: .canvas,
            canvasToCell: canvasToCell(context.cellRect),
            timeBase: .strokeRelativeMs,
            samples: samples,
            tool: ToolInfo(
                brushId: brushId,
                brushVersion: brushVersion,
                nominalWidth: Double(context.toolWidth / context.cellRect.width)
            ),
            inputSource: .pencilKitStrokePath
        )
    }

    /// 음절 칸 → [0,1]² 변환.
    public static func canvasToCell(_ rect: CGRect) -> Affine2D {
        Affine2D(
            a: 1 / rect.width, b: 0, c: 0, d: 1 / rect.height,
            tx: -rect.minX / rect.width, ty: -rect.minY / rect.height
        )
    }

    /// 복구용 PencilKit 고유 원본. 획 하나만 담는다.
    public static func nativeOriginal(_ stroke: PKStroke) -> Data {
        PKDrawing(strokes: [stroke]).dataRepresentation()
    }
}
