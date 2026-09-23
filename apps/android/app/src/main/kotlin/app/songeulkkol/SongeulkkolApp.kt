package app.songeulkkol

import android.app.Application
import androidx.core.content.ContextCompat
import app.songeulkkol.capture.CaptureProject
import app.songeulkkol.capture.GeneratedFont
import java.io.File

/** 저장 큐·세션은 화면이 아니라 프로젝트 단위로 산다. 작성 화면을 다시 열어도 저장소를 다시 열지 않는다. */
class SongeulkkolApp : Application() {
    val project: CaptureProject by lazy {
        CaptureProject(File(filesDir, "projects"), "prototype", "프로토타입", ContextCompat.getMainExecutor(this))
    }

    /**
     * 미리보기 화면에 넘길 생성 결과. 폰트 바이트가 Intent 크기 한도를 넘을 수 있어 프로세스 안에서 건넨다.
     * 프로세스가 다시 시작되면 비어 있고, 미리보기는 닫힌다(작성 화면에서 다시 만들면 된다).
     */
    var preview: GeneratedFont? = null
}
