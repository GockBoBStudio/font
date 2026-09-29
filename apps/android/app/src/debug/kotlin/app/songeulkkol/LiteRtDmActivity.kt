package app.songeulkkol

import android.content.Intent
import android.os.Bundle
import android.util.Log
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import org.tensorflow.lite.Interpreter
import org.tensorflow.lite.gpu.CompatibilityList
import org.tensorflow.lite.gpu.GpuDelegate

/**
 * `OnDeviceDmActivity`와 같은 시험을 LiteRT로 한다(범용 안드로이드 GPU 위임 확인). 모델은 `ml/ondevice/export_litert.py`가 만든
 * `dm_encoder.tflite`·`dm_decoder_b32.tflite`·`persistent.bin`을 앱 내부 `files/dm/`에 둔다. Intent extra `gpu`(기본 true): 디코더를 GPU 위임으로,
 * false면 CPU(XNNPACK). 인코더는 늘 CPU다.
 * 입력·출력 텐서 순서는 모델 서명을 따르지 않고 이름으로 찾는다(`mem`, `skip_mem`, `addr` / `img`).
 */
class LiteRtDmActivity : ComponentActivity() {
    private companion object {
        const val TAG = "SongeulkkolDm"
        const val N_ADDR = 68
        const val SIZE = 128
        const val BATCH = 32
        const val FEAT = 256 * 16 * 16
        const val SKIP = 128 * 32 * 32
    }

    private lateinit var log: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        log = TextView(this).apply { textSize = 14f; setPadding(32, 96, 32, 32) }
        setContentView(ScrollView(this).apply { addView(log) })
        val app = application as SongeulkkolApp
        val gpu = intent.getBooleanExtra("gpu", true)
        val staged = intent.getBooleanExtra("staged", true)
        val started = System.nanoTime()
        // 1단계: 미리보기 예문 글자만 만들어 먼저 보여 준다. 2단계: 나머지까지 만들어 같은 리비전으로 다시 게시하고 미리보기를 바꾼다.
        val first = if (staged) PreviewActivity.AI_SAMPLE.filter { it in '가'..'힣' }.toSet() else null
        fun phase(only: Set<Char>?, label: String, next: (() -> Unit)?) {
            app.ai.saveQueue.generateAi("손글꼴 AI(LiteRT)", { run(gpu, only) }) { result ->
                result
                    .onSuccess { font ->
                        val ai = font.ai!!
                        say("$label: 폰트 ${ai.mapped.length}자, 이번 ${"%.1f".format(ai.seconds)}초 = 생성 ${"%.1f".format(ai.requestSeconds)}초 + 윤곽·TTF ${"%.1f".format(ai.buildSeconds)}초, 시작부터 ${"%.1f".format((System.nanoTime() - started) / 1e9)}초")
                        app.preview = font
                        startActivity(
                            Intent(this, PreviewActivity::class.java)
                                .putExtra(PreviewActivity.EXTRA_FAMILY, "손글꼴 AI(LiteRT)")
                                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
                        )
                        next?.invoke()
                    }
                    .onFailure { say("실패: $it"); Log.e(TAG, "실패", it) }
            }
        }
        if (first != null) phase(first, "1단계(예문 ${first.size}자)") { phase(null, "2단계(전체)", null) } else phase(null, "전체", null)
    }

    private fun say(line: String) {
        Log.i(TAG, line)
        runOnUiThread { log.append(line + "\n") }
    }

    private fun options(gpu: Boolean): Interpreter.Options = Interpreter.Options().apply {
        if (gpu && CompatibilityList().isDelegateSupportedOnThisDevice) {
            // fp16이면 글자가 깨진다(특징값이 최대 약 2만이라 fp16 오차가 크다). GPU에서도 fp32로 계산한다.
            this.addDelegate(GpuDelegate(CompatibilityList().bestOptionsForThisDevice.setPrecisionLossAllowed(false)))
        } else {
            setNumThreads(6)
        }
    }

    /** 두 단계가 같은 인코딩 결과와 모델을 쓴다. 생성 스레드에서만 접근한다. */
    private var state: State? = null
    private val made = HashMap<Int, ByteArray>()

    private class State(val decoder: Interpreter, val mem: FloatArray, val skipMem: FloatArray, val geometry: FloatArray, val targets: IntArray)

    private fun floats(n: Int): ByteBuffer = ByteBuffer.allocateDirect(n * 4).order(ByteOrder.nativeOrder())

    /** 처음 부르면 모델을 열고 참고 글자를 인코딩한다. 그 뒤에는 저장해 둔 특징을 쓴다. */
    private fun prepare(gpu: Boolean): State {
        state?.let { return it }
        val dir = File(filesDir, "dm")
        val input = ByteBuffer.wrap(File(dir, "dm_input.bin").readBytes()).order(ByteOrder.LITTLE_ENDIAN)
        val nRef = input.int
        val refCps = IntArray(nRef)
        val refImgs = Array(nRef) { FloatArray(SIZE * SIZE) }
        for (i in 0 until nRef) {
            refCps[i] = input.int
            for (k in 0 until SIZE * SIZE) refImgs[i][k] = (input.get().toInt() and 0xFF) / 127.5f - 1f
        }
        val geometry = FloatArray(4) { input.float }
        val targets = IntArray(input.int) { input.int }

        var t = System.nanoTime()
        fun lap(): Double = ((System.nanoTime() - t) / 1e9).also { t = System.nanoTime() }
        val supported = CompatibilityList().isDelegateSupportedOnThisDevice
        // 인코더의 주의 블록(BATCH_MATMUL·브로드캐스트)은 GPU 위임이 지원하지 않는다. 36회뿐이라 CPU로 돌리고 디코더만 GPU에 올린다.
        val encoder = Interpreter(File(dir, "dm_encoder.tflite"), options(false))
        val decoder = Interpreter(File(dir, "dm_decoder_b$BATCH.tflite"), options(gpu))
        say("GPU 요청 $gpu, 이 기기 GPU 위임 지원 $supported, 모델 로드 ${"%.2f".format(lap())}초")

        val mem = FloatArray(N_ADDR * FEAT)
        val skipMem = FloatArray(N_ADDR * SKIP)
        val count = IntArray(N_ADDR)
        val img = floats(SIZE * SIZE)
        val encOut = (0 until encoder.outputTensorCount).associate { encoder.getOutputTensor(it).name() to it }
        val featIdx = encOut.entries.first { it.key.contains("feat") || encoder.getOutputTensor(it.value).numElements() == 3 * FEAT }.value
        val skipIdx = encOut.values.first { it != featIdx }
        val feat = floats(3 * FEAT)
        val skip = floats(3 * SKIP)
        for (i in 0 until nRef) {
            img.clear(); img.asFloatBuffer().put(refImgs[i])
            feat.clear(); skip.clear()
            encoder.runForMultipleInputsOutputs(arrayOf(img), mapOf(featIdx to feat, skipIdx to skip))
            val f = feat.rewind().let { feat.asFloatBuffer() }
            val s = skip.rewind().let { skip.asFloatBuffer() }
            val addr = addresses(refCps[i])
            for (r in 0 until 3) {
                val a = addr[r]
                for (k in 0 until FEAT) mem[a * FEAT + k] += f.get(r * FEAT + k)
                for (k in 0 until SKIP) skipMem[a * SKIP + k] += s.get(r * SKIP + k)
                count[a]++
            }
        }
        encoder.close()
        for (a in 0 until N_ADDR) if (count[a] > 1) {
            for (k in 0 until FEAT) mem[a * FEAT + k] /= count[a].toFloat()
            for (k in 0 until SKIP) skipMem[a * SKIP + k] /= count[a].toFloat()
        }
        // 영속 메모리(주소별 학습된 편향, 입력과 무관)를 동적 메모리 평균에 더해 둔다. 디코더는 고른 특징만 받는다.
        val persistent = ByteBuffer.wrap(File(dir, "persistent.bin").readBytes()).order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer()
        for (k in 0 until N_ADDR * FEAT) mem[k] += persistent.get(k)
        say("인코더 ${nRef}자 ${"%.2f".format(lap())}초")
        return State(decoder, mem, skipMem, geometry, targets).also { state = it }
    }

    /** 생성 스레드에서 불린다. `only`가 있으면 그 글자만 새로 만들고, 없으면 나머지를 모두 만든다. 지금까지 만든 글자를 모두 담은 `DMF1` 응답. */
    private fun run(gpu: Boolean, only: Set<Char>?): ByteArray {
        val st = prepare(gpu)
        val todo = st.targets.filter { it !in made && (only == null || it.toChar() in only) }
        var t = System.nanoTime()
        val decoder = st.decoder
        val compBuf = floats(BATCH * 3 * FEAT)
        val skipBuf = floats(BATCH * 3 * SKIP)
        val compIdx = (0 until decoder.inputTensorCount).first { decoder.getInputTensor(it).numElements() == BATCH * 3 * FEAT }
        val inputs = arrayOfNulls<Any>(2).also { it[compIdx] = compBuf; it[1 - compIdx] = skipBuf }
        val outBuf = floats(BATCH * SIZE * SIZE)
        for (start in todo.indices step BATCH) {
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
            decoder.runForMultipleInputsOutputs(inputs, mapOf(0 to outBuf))
            val o = outBuf.rewind().let { outBuf.asFloatBuffer() }
            for (i in 0 until n) {
                made[todo[start + i]] = ByteArray(SIZE * SIZE) { k ->
                    ((o.get(i * SIZE * SIZE + k).coerceIn(-1f, 1f) + 1f) * 127.5f).toInt().toByte()
                }
            }
        }
        val sec = (System.nanoTime() - t) / 1e9
        say("디코더 ${todo.size}자 ${"%.2f".format(sec)}초" + if (todo.isNotEmpty()) " (글자당 ${"%.1f".format(sec * 1000 / todo.size)}ms)" else "")
        if (only == null) { decoder.close(); state = null }

        val cps = made.keys.sorted()
        val out = ByteBuffer.allocate(4 + 2 + 16 + 4 + cps.size * (4 + SIZE * SIZE)).order(ByteOrder.LITTLE_ENDIAN)
        out.put("DMF1".toByteArray()).putShort(SIZE.toShort())
        st.geometry.forEach { out.putFloat(it) }
        out.putInt(cps.size)
        for (cp in cps) out.putInt(cp).put(made.getValue(cp))
        return out.array()
    }

    private fun addresses(cp: Int): IntArray {
        val k = cp - 0xAC00
        return intArrayOf(k / 588, 19 + (k % 588) / 28, 40 + k % 28)
    }
}
