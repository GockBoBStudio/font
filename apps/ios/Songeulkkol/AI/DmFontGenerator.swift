import CoreML
import Foundation

/// 기기 안 AI 생성(공개 DM-Font, Android `DmFontGenerator`와 같은 구성). Core ML로 돌린다(실기기 iPad Air M2 실측: 인코더 CPU fp32 +
/// 디코더 Neural Engine fp16이 2,350자 약 7초로 LiteRT Metal(약 17초)보다 빠르고 메모리도 적었다, `apps/ios_bench`).
///
/// 1. 입력: Rust가 참고 글자를 그리고 좌표 변환을 구한다(`aiInput` → `dm_input.bin` 형식).
/// 2. 인코더(CPU, 참고 글자마다 한 번): 자리별 특징 → 자모 주소별 평균(동적 메모리)에 영속 메모리(`persistent.bin`)를 더한다.
/// 3. 디코더(Neural Engine, 32자 배치): 만들 글자마다 초·중·종성 주소의 특징으로 글자를 그린다.
/// 4. 결과는 `DMF1` 응답(서버·Android와 같은 형식)이다.
/// 생성 스레드에서만 부른다. 모델은 부를 때마다 열고 끝나면 놓는다.
final class DmFontGenerator {
    static let size = 128
    static let nAddr = 68
    static let feat = 256 * 16 * 16
    static let skip = 128 * 32 * 32
    static let batch = 32
    static let px = size * size

    enum Failure: Error { case modelMissing(String), badShape(String) }

    /// 앱에 생성 모델(인코더·디코더·분할·영속 메모리)이 모두 들어 있는지. 빠진 빌드에서는 만들기를 시작하지 않는다.
    static var modelsAvailable: Bool {
        ["DmEncoder32", "DmDecoderPlain", "SegUnet"].allSatisfy { Bundle.main.url(forResource: $0, withExtension: "mlmodelc") != nil }
            && Bundle.main.url(forResource: "persistent", withExtension: "bin") != nil
    }

    /// 진행(완료 단위, 전체 단위). 단위는 참고 글자 수 + 만들 글자 수다.
    var onProgress: (Int, Int) -> Void = { _, _ in }
    /// 글자 하나가 만들어질 때마다 부른다(회색조 128², 생성 스레드).
    var onGlyph: ([UInt8]) -> Void = { _ in }
    /// 점검 지점마다 부른다. 취소됐으면 `GenerationCancelled`를 던져 멈춘다(모델은 `prediction`이 끝난 뒤 정리된다).
    var checkCancelled: () throws -> Void = {}

    private var doneUnits = 0
    private var totalUnits = 0

    /// `input`은 `aiInput`이 돌려준 바이트다. 돌려주는 값은 `DMF1` 응답이다.
    func generate(input data: Data) throws -> Data {
        let input = try Input(data: data)
        doneUnits = 0
        totalUnits = input.refCps.count + input.targets.count
        let (mem, skipMem) = try encode(input)
        let made = try decode(input, mem: mem, skipMem: skipMem)
        return Self.response(made, geometry: input.geometry)
    }

    // MARK: 입력

    private struct Input {
        let refCps: [Int32], refImgs: [[Float]], geometry: [Float], targets: [Int32]

        init(data: Data) throws {
            var pos = 0
            func int32() throws -> Int32 {
                guard pos + 4 <= data.count else { throw Failure.badShape("입력이 짧다") }
                defer { pos += 4 }
                return data.withUnsafeBytes { $0.loadUnaligned(fromByteOffset: pos, as: Int32.self) }
            }
            let n = Int(try int32())
            var cps = [Int32](), imgs = [[Float]]()
            for _ in 0 ..< n {
                cps.append(try int32())
                guard pos + DmFontGenerator.px <= data.count else { throw Failure.badShape("참고 이미지가 짧다") }
                imgs.append((0 ..< DmFontGenerator.px).map { Float(data[data.startIndex + pos + $0]) / 127.5 - 1 })
                pos += DmFontGenerator.px
            }
            refCps = cps
            refImgs = imgs
            geometry = try (0 ..< 4).map { _ in Float(bitPattern: UInt32(bitPattern: try int32())) }
            targets = try (0 ..< Int(try int32())).map { _ in try int32() }
        }
    }

    /// 초성 0–18, 중성 19–39, 종성 40–67(Android `addresses`와 같다).
    private static func addresses(_ cp: Int32) -> [Int] {
        let k = Int(cp) - 0xAC00
        return [k / 588, 19 + (k % 588) / 28, 40 + k % 28]
    }

    // MARK: 인코더

    private func encode(_ input: Input) throws -> (mem: [Float], skip: [Float]) {
        let encoder = try Self.load("DmEncoder32", units: .cpuOnly)
        var mem = [Float](repeating: 0, count: Self.nAddr * Self.feat)
        var skipMem = [Float](repeating: 0, count: Self.nAddr * Self.skip)
        var count = [Int](repeating: 0, count: Self.nAddr)
        for (i, img) in input.refImgs.enumerated() {
            try checkCancelled()
            let out = try encoder.prediction(from: MLDictionaryFeatureProvider(dictionary: ["img": try Self.array([1, 1, 128, 128], img)]))
            // 출력 이름은 변환기가 정한다. 원소 수로 고른다(Android와 같다).
            var feat: [Float]?, skip: [Float]?
            for name in out.featureNames {
                guard let a = out.featureValue(for: name)?.multiArrayValue else { continue }
                if a.count == 3 * Self.feat { feat = Self.floats(a) } else if a.count == 3 * Self.skip { skip = Self.floats(a) }
            }
            guard let feat, let skip else { throw Failure.badShape("인코더 출력") }
            for (row, a) in Self.addresses(input.refCps[i]).enumerated() {
                for k in 0 ..< Self.feat { mem[a * Self.feat + k] += feat[row * Self.feat + k] }
                for k in 0 ..< Self.skip { skipMem[a * Self.skip + k] += skip[row * Self.skip + k] }
                count[a] += 1
            }
            advance(1)
        }
        for a in 0 ..< Self.nAddr where count[a] > 1 {
            let c = Float(count[a])
            for k in 0 ..< Self.feat { mem[a * Self.feat + k] /= c }
            for k in 0 ..< Self.skip { skipMem[a * Self.skip + k] /= c }
        }
        // 영속 메모리(주소별 학습된 편향, 입력과 무관)를 더한다.
        guard let url = Bundle.main.url(forResource: "persistent", withExtension: "bin") else { throw Failure.modelMissing("persistent.bin") }
        let persistent = try Data(contentsOf: url, options: .mappedIfSafe)
        guard persistent.count >= Self.nAddr * Self.feat * 4 else { throw Failure.badShape("persistent.bin") }
        persistent.withUnsafeBytes { raw in
            let p = raw.bindMemory(to: Float.self)
            for k in 0 ..< Self.nAddr * Self.feat { mem[k] += p[k] }
        }
        return (mem, skipMem)
    }

    // MARK: 디코더

    private func decode(_ input: Input, mem: [Float], skipMem: [Float]) throws -> [Int32: [UInt8]] {
        let decoder = try Self.load("DmDecoderPlain", units: .cpuAndNeuralEngine)
        var made: [Int32: [UInt8]] = [:]
        // 입력 배열은 한 번만 만들어 배치마다 같은 메모리에 채운다(`prediction`은 동기 호출이라 끝나면 다시 써도 된다).
        let comp = try MLMultiArray(shape: [Self.batch, 3, 256, 16, 16].map { NSNumber(value: $0) }, dataType: .float32)
        let skip = try MLMultiArray(shape: [Self.batch, 3, 128, 32, 32].map { NSNumber(value: $0) }, dataType: .float32)
        let inputs = try MLDictionaryFeatureProvider(dictionary: ["comp": comp, "skip": skip])
        let todo = input.targets
        var start = 0
        while start < todo.count {
            try checkCancelled()
            let n = min(Self.batch, todo.count - start)
            // 모자란 자리는 마지막 글자로 채운다(배치 크기가 고정이다).
            for i in 0 ..< Self.batch {
                for (row, a) in Self.addresses(todo[start + min(i, n - 1)]).enumerated() {
                    Self.copyRow(from: mem, row: a, length: Self.feat, to: comp, at: (i * 3 + row) * Self.feat)
                    Self.copyRow(from: skipMem, row: a, length: Self.skip, to: skip, at: (i * 3 + row) * Self.skip)
                }
            }
            let out = try decoder.prediction(from: inputs)
            guard let a = out.featureValue(for: "out")?.multiArrayValue else { throw Failure.badShape("디코더 출력") }
            let o = Self.floats(a)
            for i in 0 ..< n {
                let glyph = (0 ..< Self.px).map { UInt8(((max(-1, min(1, o[i * Self.px + $0])) + 1) * 127.5).rounded(.down)) }
                made[todo[start + i]] = glyph
                onGlyph(glyph)
            }
            start += n
            advance(n)
        }
        return made
    }

    /// `table`의 `row`번째 행(`length`개)을 `array`의 `at`번째 원소부터 복사한다.
    private static func copyRow(from table: [Float], row: Int, length: Int, to array: MLMultiArray, at: Int) {
        table.withUnsafeBufferPointer { _ = memcpy(array.dataPointer + at * 4, $0.baseAddress! + row * length, length * 4) }
    }

    private func advance(_ by: Int) {
        doneUnits += by
        onProgress(doneUnits, totalUnits)
    }

    // MARK: 응답

    /// `DMF1` 응답: 서버·Android와 같은 형식(Rust `font_core`가 읽는다).
    private static func response(_ made: [Int32: [UInt8]], geometry: [Float]) -> Data {
        var d = Data("DMF1".utf8)
        withUnsafeBytes(of: Int16(size).littleEndian) { d.append(contentsOf: $0) }
        for g in geometry { withUnsafeBytes(of: g.bitPattern.littleEndian) { d.append(contentsOf: $0) } }
        withUnsafeBytes(of: Int32(made.count).littleEndian) { d.append(contentsOf: $0) }
        for cp in made.keys.sorted() {
            withUnsafeBytes(of: cp.littleEndian) { d.append(contentsOf: $0) }
            d.append(contentsOf: made[cp]!)
        }
        return d
    }

    // MARK: Core ML 도우미

    static func load(_ name: String, units: MLComputeUnits) throws -> MLModel {
        guard let url = Bundle.main.url(forResource: name, withExtension: "mlmodelc") else { throw Failure.modelMissing(name) }
        let cfg = MLModelConfiguration()
        cfg.computeUnits = units
        return try MLModel(contentsOf: url, configuration: cfg)
    }

    static func array(_ shape: [Int], _ data: [Float]) throws -> MLMultiArray {
        let a = try MLMultiArray(shape: shape.map { NSNumber(value: $0) }, dataType: .float32)
        data.withUnsafeBufferPointer { _ = memcpy(a.dataPointer, $0.baseAddress!, data.count * 4) }
        return a
    }

    /// 간격(strides)이 붙은 출력도 바르게 풀고, fp16 출력은 fp32로 바꾼다.
    static func floats(_ a: MLMultiArray) -> [Float] {
        let shape = a.shape.map(\.intValue), strides = a.strides.map(\.intValue)
        var out = [Float](repeating: 0, count: a.count)
        var expected = 1, contiguous = true
        for d in stride(from: shape.count - 1, through: 0, by: -1) {
            if shape[d] != 1, strides[d] != expected { contiguous = false }
            expected *= shape[d]
        }
        func at(_ offset: Int) -> Float {
            switch a.dataType {
            case .float16: return Float(a.dataPointer.load(fromByteOffset: offset * 2, as: Float16.self))
            case .float32: return a.dataPointer.load(fromByteOffset: offset * 4, as: Float.self)
            default: return a[offset].floatValue
            }
        }
        if contiguous, a.dataType == .float32 {
            out.withUnsafeMutableBufferPointer { _ = memcpy($0.baseAddress!, a.dataPointer, a.count * 4) }
        } else if contiguous {
            for i in 0 ..< a.count { out[i] = at(i) }
        } else {
            var idx = [Int](repeating: 0, count: shape.count)
            for i in 0 ..< a.count {
                var off = 0
                for d in 0 ..< shape.count { off += idx[d] * strides[d] }
                out[i] = at(off)
                var d = shape.count - 1
                while d >= 0 { idx[d] += 1; if idx[d] < shape[d] { break }; idx[d] = 0; d -= 1 }
            }
        }
        return out
    }
}
