package app.songeulkkol

import android.app.Application
import androidx.core.content.ContextCompat
import app.songeulkkol.capture.CaptureProject
import app.songeulkkol.capture.GeneratedFont
import app.songeulkkol.capture.SampleSpec
import java.io.File

/** 저장 큐·세션은 화면이 아니라 프로젝트 단위로 산다. 작성 화면을 다시 열어도 저장소를 다시 열지 않는다. */
class SongeulkkolApp : Application() {
    /** 작성 화면이 여는 프로젝트. Intent에 이름으로 넣는다([EXTRA_PROJECT]). */
    enum class Kind { AI, RULE, EXPERIMENT }

    /** 기본 프로젝트: 참고 36자를 쓰고 기기 안 AI(DM-Font, `DmFontGenerator`)로 빠진 슬롯을 덮는 최소 음절(201자)을 만든다. */
    val ai: CaptureProject by lazy {
        CaptureProject(File(filesDir, "ai"), "ai36", "AI 36자", ContextCompat.getMainExecutor(this), SampleSpec.aiReferences)
    }

    /** 규칙 기반 236자(기기 안에서 조합). AI 결과와 비교용으로 debug 빌드에 남긴다. 폴더는 이전 기본 프로젝트 그대로다. */
    val project: CaptureProject by lazy {
        CaptureProject(File(filesDir, "projects"), "prototype", "프로토타입", ContextCompat.getMainExecutor(this))
    }

    /**
     * debug 빌드의 손글씨 실험 프로젝트(JAMO_PIPELINE 「손글씨 실험 절차」). 저장소가 배타 잠금이라 폴더를 따로 쓴다.
     * `scripts/pull_android_store.sh`가 이 폴더를 가져온다.
     */
    val experiment: CaptureProject by lazy {
        CaptureProject(
            File(filesDir, "experiment"),
            "experiment",
            "손글씨 실험",
            ContextCompat.getMainExecutor(this),
            SampleSpec.experiment,
        )
    }

    fun project(kind: Kind): CaptureProject = when (kind) {
        Kind.AI -> ai
        Kind.RULE -> project
        Kind.EXPERIMENT -> experiment
    }

    /**
     * 미리보기 화면에 넘길 생성 결과. 폰트 바이트가 Intent 크기 한도를 넘을 수 있어 프로세스 안에서 건넨다.
     * 프로세스가 다시 시작되면 비어 있고, 미리보기는 닫힌다(작성 화면에서 다시 만들면 된다).
     */
    var preview: GeneratedFont? = null

    /** 검수 화면(`ReviewActivity`)이 보여 줄 글자(코드 포인트 순). 프로세스가 다시 시작되면 비고, 검수 화면은 닫힌다. */
    var reviewChars: String? = null

    companion object {
        /** 작성 화면 Intent: 열 프로젝트([Kind] 이름). 없으면 AI 프로젝트. 화면을 다시 만들어도 Intent에 남는다. */
        const val EXTRA_PROJECT = "project"
    }
}
