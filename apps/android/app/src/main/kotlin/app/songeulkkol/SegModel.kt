package app.songeulkkol

import android.content.Context
import java.io.File
import java.io.FileInputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.channels.FileChannel
import android.util.Log
import org.tensorflow.lite.Interpreter
import org.tensorflow.lite.gpu.CompatibilityList
import org.tensorflow.lite.gpu.GpuDelegate
import uniffi.mobile_bridge.SegOutput
import uniffi.mobile_bridge.SegSession

/**
 * 분할 모델(`seg_unet.tflite`, 조각 품질 판정용 U-Net). AI 음절 한 장(잉크+초·중·종성 구역 4채널, `seg_input`)에서
 * 역할별 잉크 로짓 3채널을 낸다. 기본은 GPU fp16이다(다른 GPU에서의 정확도는 미확인, GPU를 못 쓰면 CPU).
 * 모델은 앱 assets `dm/`에 있다(`scripts/bundle_dm_models.sh`). 생성 스레드에서만 부른다. 부를 때마다 모델을 열고 끝나면 닫는다.
 */
class SegModel(
    private val context: Context,
    /** 모델 파일을 이 폴더에서 읽는다(debug 시험). `null`이면 assets. */
    private val modelDir: File? = null,
    /** GPU 위임으로 돌린다(못 쓰면 CPU). */
    private val useGpu: Boolean = true,
    /** GPU 계산에서 fp16을 허용한다(`useGpu`일 때). SM-S937N 한 대에서만 확인했다: PyTorch와 마스크 IoU 0.99994, CPU fp32 대비 약 2.1배 빠름. */
    private val allowFp16: Boolean = true,
    private val log: (String) -> Unit = {},
    /** 음절 하나를 마칠 때마다 `(마친 수, 전체)`(생성 스레드에서 온다). */
    private val onProgress: (done: Int, total: Int) -> Unit = { _, _ -> },
) {
    companion object {
        private const val NAME = "seg_unet.tflite"
        private const val SIZE = 128
        /** 한 번에 만드는 입력 장수(32장 = 입력 8MiB). */
        private const val BATCH = 32
    }

    /**
     * `codepoints`(`seg_plan`)의 음절마다 모델을 돌려 역할 마스크(로짓 > 0, `SegOutput` 참고)를 낸다.
     * 입력(256KiB)과 로짓(192KiB)이 커서 [BATCH]장씩 만들어 돌리고 바로 마스크(6KiB)로 줄인다.
     */
    fun run(response: ByteArray, codepoints: List<UInt>): List<SegOutput> {
        val started = System.nanoTime()
        val (interpreter, delegate) = open()
        try {
            val inBuf = ByteBuffer.allocateDirect(4 * SIZE * SIZE * 4).order(ByteOrder.nativeOrder())
            val outBuf = ByteBuffer.allocateDirect(3 * SIZE * SIZE * 4).order(ByteOrder.nativeOrder())
            val out = ArrayList<SegOutput>(codepoints.size)
            // 응답은 한 번만 읽는다(`SegSession`).
            SegSession(response).use { session ->
              for (batch in codepoints.chunked(BATCH)) {
                for (r in session.inputs(batch)) {
                    require(r.input.size == inBuf.capacity()) { "분할 모델 입력 크기 ${r.input.size}" }
                    inBuf.clear(); inBuf.put(r.input); inBuf.rewind()
                    outBuf.clear()
                    interpreter.run(inBuf, outBuf)
                    out.add(SegOutput(r.codepoint, pack(outBuf)))
                    onProgress(out.size, codepoints.size)
                }
              }
            }
            log("분할(GPU $useGpu, fp16 $allowFp16) ${out.size}장 ${"%.2f".format((System.nanoTime() - started) / 1e9)}초")
            return out
        } finally {
            interpreter.close()
            delegate?.close()
        }
    }

    /** 로짓 [3,SIZE,SIZE]를 역할마다 `size²`비트로 묶는다(numpy `packbits(bitorder="little")`, 로짓 > 0). */
    private fun pack(logits: ByteBuffer): ByteArray {
        val per = (SIZE * SIZE + 7) / 8
        val bits = ByteArray(3 * per)
        val f = logits.rewind().let { logits.asFloatBuffer() }
        for (r in 0 until 3) for (i in 0 until SIZE * SIZE) {
            if (f.get(r * SIZE * SIZE + i) > 0f) bits[r * per + i / 8] = (bits[r * per + i / 8].toInt() or (1 shl (i % 8))).toByte()
        }
        return bits
    }

    private fun open(): Pair<Interpreter, GpuDelegate?> {
        if (useGpu) {
            val compat = CompatibilityList()
            try {
                if (compat.isDelegateSupportedOnThisDevice) {
                    val delegate = GpuDelegate(compat.bestOptionsForThisDevice.setPrecisionLossAllowed(allowFp16))
                    try {
                        return Interpreter(load(), Interpreter.Options().addDelegate(delegate)) to delegate
                    } catch (e: IllegalArgumentException) {
                        delegate.close()
                        Log.w("SegModel", "GPU 위임 실패, CPU로", e)
                    }
                }
            } finally {
                compat.close()
            }
        }
        val threads = Runtime.getRuntime().availableProcessors().coerceIn(1, 6)
        return Interpreter(load(), Interpreter.Options().setNumThreads(threads)) to null
    }

    private fun load(): java.nio.MappedByteBuffer = try {
        if (modelDir != null) {
            FileInputStream(File(modelDir, NAME)).channel.use { it.map(FileChannel.MapMode.READ_ONLY, 0, it.size()) }
        } else {
            context.assets.openFd("${DmFontGenerator.ASSET_DIR}/$NAME").use { fd ->
                FileInputStream(fd.fileDescriptor).channel.use { it.map(FileChannel.MapMode.READ_ONLY, fd.startOffset, fd.declaredLength) }
            }
        }
    } catch (e: IOException) {
        throw DmFontGenerator.ModelMissing(NAME, e)
    }
}
