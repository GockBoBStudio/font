package app.songeulkkol

import android.os.Bundle
import android.os.Debug
import android.util.Log
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.concurrent.thread
import uniffi.mobile_bridge.SegSession

/**
 * 분할 모델([SegModel]) 기기 실측 화면. `scripts/make_seg_bench.py`가 만든 `files/seg/resp.bin`(DMF1)의 음절을 분할하고,
 * 같은 폴더의 `ref.bin`(PyTorch 결과)과 마스크 IoU를 비교한다.
 * `adb shell am start -n com.gockbobstudio.songeulkkol/app.songeulkkol.SegBenchActivity --ei n 1454 --ez files false`
 *
 * - `dir`(기본 앱 외부 files/seg): 입력 폴더. 권한 문제가 있으면 /data/local/tmp/seg(adb push, chmod -R a+rX).
 * - `gpu`(기본 true): GPU 위임. `fp16`(기본 true): GPU에서 fp16 계산 허용. 둘 다 false면 CPU fp32.
 * - `n`(기본 1454): 분할할 음절 수(앞에서부터). k=10 기준 약 1,454장이다.
 * - `files`(기본 false): 모델을 assets 대신 `files/seg/seg_unet.tflite`에서 읽는다.
 */
class SegBenchActivity : ComponentActivity() {
    private lateinit var log: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        log = TextView(this).apply { textSize = 14f; setPadding(32, 96, 32, 32) }
        setContentView(ScrollView(this).apply { addView(log) })
        val dir = File(intent.getStringExtra("dir") ?: File(getExternalFilesDir(null), "seg").path)
        val n = intent.getIntExtra("n", 1454)
        val model = SegModel(applicationContext, if (intent.getBooleanExtra("files", false)) dir else null,
            useGpu = intent.getBooleanExtra("gpu", true), allowFp16 = intent.getBooleanExtra("fp16", true), log = ::say)
        thread {
            try {
                val response = File(dir, "resp.bin").readBytes()
                val ref = readRef(File(dir, "ref.bin"))
                val cps = ref.keys.sorted().take(n)
                // Rust가 입력을 만드는 시간(음절 32장씩)과 모델 시간을 따로 잰다.
                var t = System.nanoTime()
                SegSession(response).use { s -> cps.chunked(32).forEach { s.inputs(it.map(Int::toUInt)) } }
                say("입력 만들기(Rust) ${cps.size}장 ${"%.2f".format((System.nanoTime() - t) / 1e9)}초")
                val heapBefore = Debug.getNativeHeapAllocatedSize() / 1e6
                t = System.nanoTime()
                val out = model.run(response, cps.map { it.toUInt() })
                val sec = (System.nanoTime() - t) / 1e9
                say("분할 전체(입력+모델) ${out.size}장 ${"%.2f".format(sec)}초 = 장당 ${"%.1f".format(sec * 1000 / out.size)}ms")
                say("메모리: 네이티브 힙 ${"%.0f".format(heapBefore)}→${"%.0f".format(Debug.getNativeHeapAllocatedSize() / 1e6)}MB, 앱 PSS ${Debug.getPss() / 1024}MB")
                var inter = 0L
                var union = 0L
                for (o in out) {
                    val a = o.mask
                    val b = ref.getValue(o.codepoint.toInt())
                    for (i in a.indices) {
                        val x = a[i].toInt() and 0xFF
                        val y = b[i].toInt() and 0xFF
                        inter += Integer.bitCount(x and y)
                        union += Integer.bitCount(x or y)
                    }
                }
                say("PyTorch와 마스크 IoU ${"%.5f".format(inter.toDouble() / union.coerceAtLeast(1))} (${out.size}장)")
            } catch (e: Throwable) {
                Log.e("SegBench", "실패", e)
                say("실패: $e")
            }
        }
    }

    private fun readRef(f: File): Map<Int, ByteArray> {
        val b = ByteBuffer.wrap(f.readBytes()).order(ByteOrder.LITTLE_ENDIAN)
        val count = b.int
        val per = 3 * ((128 * 128 + 7) / 8)
        val m = LinkedHashMap<Int, ByteArray>()
        repeat(count) { val cp = b.int; m[cp] = ByteArray(per).also { b.get(it) } }
        return m
    }

    private fun say(line: String) {
        Log.i("SegBench", line)
        runOnUiThread { log.append(line + "\n") }
    }
}
