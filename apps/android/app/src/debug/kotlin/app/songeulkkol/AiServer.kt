package app.songeulkkol

import android.util.Log
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/**
 * AI 생성 서버(`ml/server/dmfont_server.py`) 호출(debug 전용). 앱은 기기 안에서 만들고([DmFontGenerator]), 이것은 서버 결과와
 * 비교할 때만 쓴다. 개발 Mac에서 돌리고 `adb reverse`로 잇는다.
 * 본문은 쓴 참고 글자 TTF, 응답은 글자 이미지 묶음(`font_core::ai_font::parse_images`)이다. gzip은
 * `HttpURLConnection`이 알아서 요청·해제한다. 생성 스레드에서만 부른다.
 */
object AiServer {
    private const val LOG_TAG = "Songeulkkol"
    private const val CONNECT_TIMEOUT_MS = 5_000
    /** 2,350자 생성·전송. Mac MPS 실측 약 10초라 넉넉히 둔다. */
    private const val READ_TIMEOUT_MS = 300_000

    class ServerException(val code: Int) : IOException("AI server HTTP $code")

    fun generate(ttf: ByteArray): ByteArray {
        val connection = URL("${BuildConfig.AI_SERVER_URL}/generate").openConnection() as HttpURLConnection
        try {
            connection.connectTimeout = CONNECT_TIMEOUT_MS
            connection.readTimeout = READ_TIMEOUT_MS
            connection.requestMethod = "POST"
            connection.doOutput = true
            connection.setFixedLengthStreamingMode(ttf.size)
            connection.setRequestProperty("Content-Type", "font/ttf")
            connection.outputStream.use { it.write(ttf) }
            val code = connection.responseCode
            if (code != HttpURLConnection.HTTP_OK) throw ServerException(code)
            // 글자 수·시간만 남긴다(손글씨 내용 없음).
            connection.getHeaderField("X-Generation-Stats")?.let { Log.i(LOG_TAG, "AI 생성 $it") }
            return connection.inputStream.use { it.readBytes() }
        } finally {
            connection.disconnect()
        }
    }
}
