package app.songeulkkol

import android.content.Context
import android.util.Log
import java.io.File
import java.io.FileInputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.MappedByteBuffer
import java.nio.channels.FileChannel
import org.tensorflow.lite.Interpreter
import org.tensorflow.lite.gpu.CompatibilityList
import org.tensorflow.lite.gpu.GpuDelegate
import uniffi.mobile_bridge.dmInput

/**
 * 기기 안 AI 생성(공개 DM-Font, ML_PLAN 「기기 안 생성」). 쓴 글자 TTF → 쓴 글자가 못 채운 슬롯을 덮는 최소 음절(`coverage::generation_plan`) 이미지(`DMF1`, 서버 응답과 같은 형식).
 *
 * 1. 입력: Rust가 참고 글자를 공개 코드 방식으로 그리고 좌표 변환을 구한다(`dmInput`, `font_core::dm_input`).
 * 2. 인코더(CPU, 참고 글자마다 한 번): 자리별 특징 → 자모 주소별 평균(동적 메모리) + 영속 메모리.
 * 3. 디코더(GPU fp16, 배치 32): 글자마다 초·중·종성 주소의 특징을 골라 넣는다.
 *
 * 모델은 앱 assets `dm/`에 있다(`scripts/bundle_dm_models.sh`). 디코더는 fp16 계산용으로 바꾼 것(`export_litert.py --fp16-safe`)이라
 * 입력을 [IN_SCALE]로 나눠 넣는다. GPU fp16 결과가 비정상(거의 회색)이면 fp32 계산으로, GPU 위임을 못 쓰면 CPU로 돌린다.
 * 생성 스레드에서만 부른다. 부를 때마다 모델을 열고 끝나면 닫는다.
 */
class DmFontGenerator(
    private val context: Context,
    /** 모델 파일을 이 폴더에서 읽는다(debug 시험). `null`이면 assets. */
    private val modelDir: File? = null,
    /** 모델 파일 이름 뒤에 붙는 말(debug 시험). */
    private val weights: String = "_wfp16",
    /** 디코더 GPU 계산 fp16. false면 원래 디코더를 fp32로(debug 비교용). */
    private val fp16: Boolean = true,
    private val useGpu: Boolean = true,
    /** 요청 본문 → 입력(`dm_input.bin` 형식). 앱은 `SaveQueue`가 이미 입력을 만들어 주므로 그대로 쓴다. debug 시험은 쓴 글자 TTF에서 만들거나 Mac이 만든 파일로 바꾼다. */
    private val makeInput: (ByteArray) -> ByteArray = { it },
    private val log: (String) -> Unit = { Log.i(TAG, it) },
    /** 한 단위를 마칠 때마다 `(마친 수, 전체)`. 단위는 인코딩한 참고 글자와 디코딩한 글자를 합친 것이다(생성 스레드에서 온다). */
    private val onProgress: (done: Int, total: Int) -> Unit = { _, _ -> },
    /** 글자 하나를 만들 때마다 그 글자(정사각, 흰 바탕에 검은 획, 1바이트/픽셀)를 준다(생성 스레드에서 온다). */
    private val onGlyph: (gray: ByteArray) -> Unit = {},
) {
    companion object {
        private const val TAG = "SongeulkkolDm"
        private const val N_ADDR = 68
        private const val SIZE = 128
        private const val BATCH = 32
        private const val FEAT = 256 * 16 * 16
        private const val SKIP = 128 * 32 * 32
        /** fp16 디코더 입력을 나누는 값. `ml/ondevice/export_litert.py`의 `IN_SCALE`과 같아야 한다(다르면 글자가 조용히 틀린다). */
        private const val IN_SCALE = 4f
        /** 흰·검이 아닌 회색으로 치는 밝기 범위와, 이 픽셀이 글자의 1/GRAY_LIMIT을 넘으면 깨진 것으로 보는 비율. */
        private val GRAY = 32..223
        private const val GRAY_LIMIT = 4
        const val ASSET_DIR = "dm"
    }

    /** 모델 파일이 없다(assets에 넣지 않은 빌드). */
    class ModelMissing(name: String, cause: Throwable) : IOException("model $name", cause)

    private class Input(val refCps: IntArray, val refImgs: Array<FloatArray>, val geometry: FloatArray, val targets: IntArray)

    private class Decoder(val interpreter: Interpreter, val delegate: GpuDelegate?) : AutoCloseable {
        override fun close() {
            interpreter.close()
            delegate?.close()
        }
    }

    /** 인코딩 결과. 단계를 나눠 부를 때(`only`) 다시 쓴다. */
    private var state: State? = null
    private val made = HashMap<Int, ByteArray>()
    private var doneUnits = 0
    private var totalUnits = 0

    private fun advance(by: Int) {
        doneUnits += by
        onProgress(doneUnits, totalUnits)
    }

    private class State(val input: Input, val mem: FloatArray, val skipMem: FloatArray, var decoder: Decoder, var fp16: Boolean)

    /** 전부 만든다. `SaveQueue.generateComposedSeg`의 요청으로 쓴다(`input`은 `dm_input.bin` 형식). */
    fun generate(input: ByteArray): ByteArray = run(input, null)

    /**
     * `only`가 있으면 그 글자만 새로 만들고(미리보기 먼저), 없으면 나머지를 모두 만들고 모델을 닫는다.
     * 지금까지 만든 글자를 모두 담은 `DMF1`을 돌려준다.
     */
    fun run(request: ByteArray, only: Set<Char>?): ByteArray {
        val st = state ?: prepare(request).also { state = it }
        try {
            val todo = st.input.targets.filter { it !in made && (only == null || it.toChar() in only) }
            val started = System.nanoTime()
            decode(st, todo)
            val sec = (System.nanoTime() - started) / 1e9
            log("디코더 ${todo.size}자 ${"%.2f".format(sec)}초")
        } catch (e: Throwable) {
            close()
            throw e
        }
        val out = response(st.input.geometry)
        if (only == null) {
            close()
            made.clear() // 응답에 다 담겼으니, 이어지는 Rust 윤곽 따기 동안 38MB를 붙들지 않는다.
        }
        return out
    }

    fun close() {
        state?.decoder?.close()
        state = null
    }

    private fun model(name: String): MappedByteBuffer {
        try {
            if (modelDir != null) {
                return FileInputStream(File(modelDir, name)).channel.use { it.map(FileChannel.MapMode.READ_ONLY, 0, it.size()) }
            }
            // assets는 압축하지 않고 넣어(build.gradle.kts `noCompress`) 파일 그대로 메모리에 올린다.
            return context.assets.openFd("$ASSET_DIR/$name").use { fd ->
                FileInputStream(fd.fileDescriptor).channel.use { it.map(FileChannel.MapMode.READ_ONLY, fd.startOffset, fd.declaredLength) }
            }
        } catch (e: IOException) {
            throw ModelMissing(name, e)
        }
    }

    private fun decoderName() = "dm_decoder_b$BATCH${if (fp16) "_f16" else ""}$weights.tflite"

    private fun openDecoder(allowFp16: Boolean): Decoder {
        val compat = CompatibilityList()
        try {
            if (useGpu && compat.isDelegateSupportedOnThisDevice) {
                val delegate = GpuDelegate(compat.bestOptionsForThisDevice.setPrecisionLossAllowed(allowFp16))
                return try {
                    Decoder(Interpreter(model(decoderName()), Interpreter.Options().addDelegate(delegate)), delegate)
                } catch (e: IllegalArgumentException) {
                    // GPU 위임이 모델을 올리지 못했다. CPU로 한다.
                    delegate.close()
                    Log.w(TAG, "GPU 위임 실패, CPU로", e)
                    Decoder(Interpreter(model(decoderName()), Interpreter.Options().setNumThreads(cpuThreads())), null)
                }
            }
            return Decoder(Interpreter(model(decoderName()), Interpreter.Options().setNumThreads(cpuThreads())), null)
        } finally {
            compat.close()
        }
    }

    private fun cpuThreads() = Runtime.getRuntime().availableProcessors().coerceIn(1, 6)

    private fun floats(n: Int): ByteBuffer = ByteBuffer.allocateDirect(n * 4).order(ByteOrder.nativeOrder())

    private fun readInput(bytes: ByteArray): Input {
        val input = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        val nRef = input.int
        val refCps = IntArray(nRef)
        val refImgs = Array(nRef) { FloatArray(SIZE * SIZE) }
        for (i in 0 until nRef) {
            refCps[i] = input.int
            for (k in 0 until SIZE * SIZE) refImgs[i][k] = (input.get().toInt() and 0xFF) / 127.5f - 1f
        }
        val geometry = FloatArray(4) { input.float }
        val targets = IntArray(input.int) { input.int }
        return Input(refCps, refImgs, geometry, targets)
    }

    private fun prepare(request: ByteArray): State {
        var t = System.nanoTime()
        fun lap(): Double = ((System.nanoTime() - t) / 1e9).also { t = System.nanoTime() }
        val input = readInput(makeInput(request))
        doneUnits = 0
        totalUnits = input.refCps.size + input.targets.size
        log("입력 ${input.refCps.size}자 → 만들 글자 ${input.targets.size}자 ${"%.2f".format(lap())}초")

        // 인코더의 주의 블록(BATCH_MATMUL·브로드캐스트)은 GPU 위임이 지원하지 않는다. 참고 글자 수만큼만 돌아 CPU로 한다.
        val mem = FloatArray(N_ADDR * FEAT)
        val skipMem = FloatArray(N_ADDR * SKIP)
        val count = IntArray(N_ADDR)
        Interpreter(model("dm_encoder$weights.tflite"), Interpreter.Options().setNumThreads(cpuThreads())).use { encoder ->
            val outs = (0 until encoder.outputTensorCount)
            val featIdx = outs.first { encoder.getOutputTensor(it).numElements() == 3 * FEAT }
            val skipIdx = outs.first { it != featIdx }
            val img = floats(SIZE * SIZE)
            val feat = floats(3 * FEAT)
            val skip = floats(3 * SKIP)
            for (i in input.refCps.indices) {
                img.clear(); img.asFloatBuffer().put(input.refImgs[i])
                feat.clear(); skip.clear()
                encoder.runForMultipleInputsOutputs(arrayOf(img), mapOf(featIdx to feat, skipIdx to skip))
                val f = feat.rewind().let { feat.asFloatBuffer() }
                val s = skip.rewind().let { skip.asFloatBuffer() }
                addresses(input.refCps[i]).forEachIndexed { r, a ->
                    for (k in 0 until FEAT) mem[a * FEAT + k] += f.get(r * FEAT + k)
                    for (k in 0 until SKIP) skipMem[a * SKIP + k] += s.get(r * SKIP + k)
                    count[a]++
                }
                advance(1)
            }
        }
        for (a in 0 until N_ADDR) if (count[a] > 1) {
            for (k in 0 until FEAT) mem[a * FEAT + k] /= count[a].toFloat()
            for (k in 0 until SKIP) skipMem[a * SKIP + k] /= count[a].toFloat()
        }
        // 영속 메모리(주소별 학습된 편향, 입력과 무관)를 더해 둔다. fp16 디코더는 입력을 IN_SCALE로 나눠 받는다.
        val persistent = model("persistent.bin").order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer()
        val scale = if (fp16) IN_SCALE else 1f
        for (k in 0 until N_ADDR * FEAT) mem[k] = (mem[k] + persistent.get(k)) / scale
        log("인코더 ${input.refCps.size}자 ${"%.2f".format(lap())}초")
        val decoder = openDecoder(allowFp16 = fp16)
        log("디코더 준비(GPU ${decoder.delegate != null}, fp16 $fp16) ${"%.2f".format(lap())}초")
        return State(input, mem, skipMem, decoder, fp16)
    }

    private fun decode(st: State, todo: List<Int>) {
        val compBuf = floats(BATCH * 3 * FEAT)
        val skipBuf = floats(BATCH * 3 * SKIP)
        val outBuf = floats(BATCH * SIZE * SIZE)
        var start = 0
        while (start < todo.size) {
            val interpreter = st.decoder.interpreter
            val compIdx = (0 until interpreter.inputTensorCount).first { interpreter.getInputTensor(it).numElements() == BATCH * 3 * FEAT }
            val inputs = arrayOfNulls<Any>(2).also { it[compIdx] = compBuf; it[1 - compIdx] = skipBuf }
            val n = minOf(BATCH, todo.size - start)
            compBuf.clear(); skipBuf.clear()
            val cf = compBuf.asFloatBuffer()
            val sf = skipBuf.asFloatBuffer()
            for (i in 0 until BATCH) {
                for (a in addresses(todo[start + minOf(i, n - 1)])) {
                    cf.put(st.mem, a * FEAT, FEAT)
                    sf.put(st.skipMem, a * SKIP, SKIP)
                }
            }
            outBuf.clear()
            interpreter.runForMultipleInputsOutputs(inputs, mapOf(0 to outBuf))
            val o = outBuf.rewind().let { outBuf.asFloatBuffer() }
            val glyphs = List(n) { i -> ByteArray(SIZE * SIZE) { k -> ((o.get(i * SIZE * SIZE + k).coerceIn(-1f, 1f) + 1f) * 127.5f).toInt().toByte() } }
            if (st.fp16 && st.decoder.delegate != null && glyphs.all(::looksBroken)) {
                // 이 GPU의 fp16 계산이 이 모델에서 깨진다(Adreno 외 미확인). fp32 계산으로 다시 연다. 같은 모델이라 입력 배율은 그대로다.
                log("GPU fp16 결과 비정상, fp32 계산으로 다시")
                st.decoder.close()
                st.decoder = openDecoder(allowFp16 = false)
                st.fp16 = false
                continue
            }
            glyphs.forEachIndexed { i, g -> made[todo[start + i]] = g; onGlyph(g) }
            start += n
            advance(n)
        }
    }

    /** 정상 글자는 흰 배경에 검은 획이라 거의 모든 픽셀이 양 끝(흰·검)이다. 회색이 넓으면 계산이 깨진 것이다. */
    private fun looksBroken(glyph: ByteArray): Boolean {
        val gray = glyph.count { (it.toInt() and 0xFF) in GRAY }
        return gray > glyph.size / GRAY_LIMIT
    }

    private fun response(geometry: FloatArray): ByteArray {
        val cps = made.keys.sorted()
        val out = ByteBuffer.allocate(4 + 2 + 16 + 4 + cps.size * (4 + SIZE * SIZE)).order(ByteOrder.LITTLE_ENDIAN)
        out.put("DMF1".toByteArray()).putShort(SIZE.toShort())
        geometry.forEach { out.putFloat(it) }
        out.putInt(cps.size)
        for (cp in cps) out.putInt(cp).put(made.getValue(cp))
        return out.array()
    }

    private fun addresses(cp: Int): IntArray {
        val k = cp - 0xAC00
        return intArrayOf(k / 588, 19 + (k % 588) / 28, 40 + k % 28)
    }
}
