import CaptureKit
import CoreML
import Foundation

/// 분할 모델(`SegUnet`, 조각 품질 판정용 U-Net). AI 음절 한 장(잉크 + 초·중·종성 구역 4채널, `SegSession.inputs`)에서 역할별
/// 잉크 3채널을 낸다. fp16 변환본이 PyTorch와 IoU 1.0000(시험 200장, `ml/ondevice/export_seg_coreml.py`)이라 그대로 쓴다.
/// 생성 스레드에서만 부른다.
final class SegModel {
    var onProgress: (Int, Int) -> Void = { _, _ in }
    var checkCancelled: () throws -> Void = {}

    /// 응답의 계획 음절마다 분할한다. `SegOutput.mask`는 역할마다 `size²`비트를 묶은 것이다.
    func run(response: Data, codepoints: [UInt32]) throws -> [SegOutput] {
        // 작은 모델이라 CPU로 충분하다(장치별 실측은 아직 없다).
        let model = try DmFontGenerator.load("SegUnet", units: .cpuOnly)
        let session = try SegSession(response: response)
        var out: [SegOutput] = []
        out.reserveCapacity(codepoints.count)
        // 입력은 크므로(음절마다 256KB) 한꺼번에 받지 않고 작은 묶음으로 부른다(`SegSession.inputs`).
        for start in stride(from: 0, to: codepoints.count, by: DmFontGenerator.batch) {
            for r in session.inputs(codepoints: Array(codepoints[start ..< min(start + DmFontGenerator.batch, codepoints.count)])) {
                try checkCancelled()
                let floats = r.input.withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }
                guard floats.count == 4 * DmFontGenerator.size * DmFontGenerator.size else { throw DmFontGenerator.Failure.badShape("분할 입력 \(r.input.count)B") }
                let result = try model.prediction(from: MLDictionaryFeatureProvider(dictionary: ["x": try DmFontGenerator.array([1, 4, 128, 128], floats)]))
                guard let a = result.featureValue(for: "out")?.multiArrayValue else { throw DmFontGenerator.Failure.badShape("분할 출력") }
                out.append(SegOutput(codepoint: r.codepoint, mask: Self.pack(DmFontGenerator.floats(a))))
                onProgress(out.count, codepoints.count)
            }
        }
        return out
    }

    /// 로짓 [3,size,size]를 역할마다 `size²`비트로 묶는다(numpy `packbits(bitorder="little")`, 로짓 > 0).
    private static func pack(_ logits: [Float]) -> Data {
        let n = DmFontGenerator.px
        let per = (n + 7) / 8
        var bits = [UInt8](repeating: 0, count: 3 * per)
        for r in 0 ..< 3 {
            for i in 0 ..< n where logits[r * n + i] > 0 {
                bits[r * per + i / 8] |= UInt8(1 << (i % 8))
            }
        }
        return Data(bits)
    }
}
