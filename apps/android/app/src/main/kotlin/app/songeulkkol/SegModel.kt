package app.songeulkkol

import android.content.Context
import java.io.File
import java.io.FileInputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.channels.FileChannel
import org.tensorflow.lite.Interpreter
import uniffi.mobile_bridge.SegOutput
import uniffi.mobile_bridge.segInputs

/**
 * 분할 모델(`seg_unet.tflite`, 조각 품질 판정용 U-Net). AI 음절 한 장(잉크+초·중·종성 구역 4채널, `seg_input`)에서
 * 역할별 잉크 로짓 3채널을 낸다. CPU fp32로만 돌린다(GPU fp16 정확도는 기기에서 확인하기 전까지 쓰지 않는다).
 * 모델은 앱 assets `dm/`에 있다(`scripts/bundle_dm_models.sh`). 생성 스레드에서만 부른다. 부를 때마다 모델을 열고 끝나면 닫는다.
 */
class SegModel(
    private val context: Context,
    /** 모델 파일을 이 폴더에서 읽는다(debug 시험). `null`이면 assets. */
    private val modelDir: File? = null,
    private val log: (String) -> Unit = {},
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
        val interpreter = Interpreter(
            load(),
            Interpreter.Options().setNumThreads(Runtime.getRuntime().availableProcessors().coerceIn(1, 6)),
        )
        try {
            val inBuf = ByteBuffer.allocateDirect(4 * SIZE * SIZE * 4).order(ByteOrder.nativeOrder())
            val outBuf = ByteBuffer.allocateDirect(3 * SIZE * SIZE * 4).order(ByteOrder.nativeOrder())
            val out = ArrayList<SegOutput>(codepoints.size)
            for (batch in codepoints.chunked(BATCH)) {
                for (r in segInputs(response, batch)) {
                    require(r.input.size == inBuf.capacity()) { "분할 모델 입력 크기 ${r.input.size}" }
                    inBuf.clear(); inBuf.put(r.input); inBuf.rewind()
                    outBuf.clear()
                    interpreter.run(inBuf, outBuf)
                    out.add(SegOutput(r.codepoint, pack(outBuf)))
                }
            }
            log("분할 ${out.size}장 ${"%.2f".format((System.nanoTime() - started) / 1e9)}초")
            return out
        } finally {
            interpreter.close()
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
