package app.songeulkkol

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.content.Intent
import android.os.Bundle
import android.util.Log
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.FloatBuffer
import java.nio.LongBuffer

/**
 * 기기 안 DM-Font 생성 시험(debug 전용). `ml/ondevice/export_onnx.py`·`make_input.py`가 만든 파일을
 * 앱 내부 `files/dm/`에 넣고 연다(`/data/local/tmp`에 올린 뒤 `run-as`로 복사. 외부 앱 폴더에 adb로 만든 폴더는 셸 소유라 앱이 못 연다). 참고 36자 → 인코더 36회 → 자모 주소별 평균(동적 메모리)
 * → 디코더로 2,350자 → 서버 응답과 같은 형식으로 묶어 기존 경로(`SaveQueue.generateAi`)로 폰트를 만들고 미리보기를 연다.
 * Intent extra: `batch`(디코더 배치, 기본 32), `threads`(기본 0 = ORT 기본), `xnnpack`(true면 XNNPACK EP).
 */
class OnDeviceDmActivity : ComponentActivity() {
    private companion object {
        const val TAG = "SongeulkkolDm"
        const val N_ADDR = 68
        const val SIZE = 128
    }

    private lateinit var log: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        log = TextView(this).apply { textSize = 14f; setPadding(32, 96, 32, 32) }
        setContentView(ScrollView(this).apply { addView(log) })
        val app = application as SongeulkkolApp
        val batch = intent.getIntExtra("batch", 32)
        val threads = intent.getIntExtra("threads", 0)
        val xnnpack = intent.getBooleanExtra("xnnpack", false)
        say("배치 $batch, 스레드 $threads, XNNPACK $xnnpack")
        app.ai.saveQueue.generateAi("손글꼴 AI(기기)", { run(batch, threads, xnnpack) }) { result ->
            result
                .onSuccess { font ->
                    say("폰트 ${font.ai!!.mapped.length}자, 전체 ${"%.1f".format(font.ai.seconds)}초(윤곽·TTF 포함)")
                    app.preview = font
                    startActivity(Intent(this, PreviewActivity::class.java).putExtra(PreviewActivity.EXTRA_FAMILY, "손글꼴 AI(기기)"))
                }
                .onFailure { say("실패: $it"); Log.e(TAG, "실패", it) }
        }
    }

    private fun say(line: String) {
        Log.i(TAG, line)
        runOnUiThread { log.append(line + "\n") }
    }

    /** 생성 스레드에서 불린다. 쓴 음절 TTF(`ignored`)는 쓰지 않고 미리 만든 입력을 쓴다. 반환값은 `DMF1` 응답. */
    private fun run(batch: Int, threads: Int, xnnpack: Boolean): ByteArray {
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

        val env = OrtEnvironment.getEnvironment()
        val opts = OrtSession.SessionOptions().apply {
            if (threads > 0) setIntraOpNumThreads(threads)
            if (xnnpack) addXnnpack(mapOf("intra_op_num_threads" to (if (threads > 0) threads else 4).toString()))
        }
        var t = System.nanoTime()
        fun lap(): Double = ((System.nanoTime() - t) / 1e9).also { t = System.nanoTime() }
        val encoder = env.createSession(File(dir, "dm_encoder.onnx").path, opts)
        val decoder = env.createSession(File(dir, "dm_decoder.onnx").path, opts)
        say("모델 로드 ${"%.2f".format(lap())}초")

        // 인코더: 참고마다 [1,3,256,16,16]·[1,3,128,32,32]. 자모 주소별로 더해 평균을 낸다.
        val featLen = 256 * 16 * 16
        val skipLen = 128 * 32 * 32
        val mem = FloatArray(N_ADDR * featLen)
        val skipMem = FloatArray(N_ADDR * skipLen)
        val count = IntArray(N_ADDR)
        for (i in 0 until nRef) {
            val addr = addresses(refCps[i])
            OnnxTensor.createTensor(env, FloatBuffer.wrap(refImgs[i]), longArrayOf(1, 1, SIZE.toLong(), SIZE.toLong())).use { img ->
                encoder.run(mapOf("img" to img)).use { out ->
                    val feat = (out[0] as OnnxTensor).floatBuffer
                    val skip = (out[1] as OnnxTensor).floatBuffer
                    for (r in 0 until 3) {
                        val a = addr[r].toInt()
                        for (k in 0 until featLen) mem[a * featLen + k] += feat.get(r * featLen + k)
                        for (k in 0 until skipLen) skipMem[a * skipLen + k] += skip.get(r * skipLen + k)
                        count[a]++
                    }
                }
            }
        }
        for (a in 0 until N_ADDR) {
            if (count[a] > 1) {
                for (k in 0 until featLen) mem[a * featLen + k] /= count[a].toFloat()
                for (k in 0 until skipLen) skipMem[a * skipLen + k] /= count[a].toFloat()
            }
        }
        say("인코더 ${nRef}자 ${"%.2f".format(lap())}초")

        val out = ByteBuffer.allocate(4 + 2 + 16 + 4 + targets.size * (4 + SIZE * SIZE)).order(ByteOrder.LITTLE_ENDIAN)
        out.put("DMF1".toByteArray()).putShort(SIZE.toShort())
        geometry.forEach { out.putFloat(it) }
        out.putInt(targets.size)
        val memT = OnnxTensor.createTensor(env, FloatBuffer.wrap(mem), longArrayOf(N_ADDR.toLong(), 256, 16, 16))
        val skipT = OnnxTensor.createTensor(env, FloatBuffer.wrap(skipMem), longArrayOf(N_ADDR.toLong(), 128, 32, 32))
        var first = 0.0
        for (start in targets.indices step batch) {
            val chunk = targets.copyOfRange(start, minOf(targets.size, start + batch))
            val addr = LongArray(chunk.size * 3)
            chunk.forEachIndexed { i, cp -> addresses(cp).copyInto(addr, i * 3) }
            OnnxTensor.createTensor(env, LongBuffer.wrap(addr), longArrayOf(chunk.size.toLong(), 3)).use { a ->
                decoder.run(mapOf("mem" to memT, "skip_mem" to skipT, "addr" to a)).use { res ->
                    val img = (res[0] as OnnxTensor).floatBuffer
                    chunk.forEachIndexed { i, cp ->
                        out.putInt(cp)
                        for (k in 0 until SIZE * SIZE) {
                            val v = ((img.get(i * SIZE * SIZE + k).coerceIn(-1f, 1f) + 1f) * 127.5f).toInt()
                            out.put(v.toByte())
                        }
                    }
                }
            }
            if (start == 0) first = lap().also { say("디코더 첫 배치 ${"%.2f".format(it)}초") }
        }
        val rest = lap()
        say("디코더 ${targets.size}자 ${"%.2f".format(first + rest)}초 (글자당 ${"%.1f".format((first + rest) * 1000 / targets.size)}ms)")
        memT.close(); skipT.close(); encoder.close(); decoder.close()
        return out.array()
    }

    /** 음절 → 메모리 주소 [초, 19+중, 40+종]. */
    private fun addresses(cp: Int): LongArray {
        val k = cp - 0xAC00
        return longArrayOf((k / 588).toLong(), (19 + (k % 588) / 28).toLong(), (40 + k % 28).toLong())
    }
}
