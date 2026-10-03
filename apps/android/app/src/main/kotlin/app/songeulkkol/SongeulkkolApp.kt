package app.songeulkkol

import android.app.Application
import androidx.core.content.ContextCompat
import com.google.android.gms.ads.MobileAds
import app.songeulkkol.ads.RewardedAdLoader
import app.songeulkkol.capture.CaptureProject

import app.songeulkkol.capture.GeneratedFont
import app.songeulkkol.capture.SampleSpec
import java.io.File

/** 저장 큐·세션은 화면이 아니라 프로젝트 단위로 산다. 작성 화면을 다시 열어도 저장소를 다시 열지 않는다. */
class SongeulkkolApp : Application() {
    override fun onCreate() {
        super.onCreate()
        // 광고 SDK는 첫 화면을 막지 않게 백그라운드에서 초기화한다. 초기화가 끝난 뒤에야 광고를 불러올 수 있다(콜백은 메인 스레드).
        Thread { MobileAds.initialize(this) { ads.onSdkReady() } }.start()
    }

    /** 예전 단일 프로젝트(첫 글씨체로 목록에 오른다, [FontLibrary.migrate]). 폴더는 `filesDir/ai` 그대로다. debug 도구도 이 프로젝트를 쓴다. */
    val ai: CaptureProject by lazy {
        CaptureProject(File(filesDir, "ai"), "ai36", "AI 36자", ContextCompat.getMainExecutor(this), SampleSpec.aiReferences)
    }

    /** 규칙 기반 236자(기기 안에서 조합). AI 결과와 비교용으로 debug 빌드에 남긴다. 폴더는 이전 기본 프로젝트 그대로다. */
    val project: CaptureProject by lazy {
        CaptureProject(File(filesDir, "projects"), "prototype", "프로토타입", ContextCompat.getMainExecutor(this))
    }

    /** AI 생성 중에 보여 주는 보상형 광고. 화면이 바뀌어도 미리 불러 둔 광고를 이어 쓰려고 앱이 들고 있는다. */
    val ads: RewardedAdLoader by lazy { RewardedAdLoader(this) }

    /** 홈에 보이는 글씨체 목록. */
    val library: FontLibrary by lazy { FontLibrary(this) }

    private val opened = HashMap<String, CaptureProject>()
    private val renameTickets = HashMap<String, Int>()

    /**
     * 화면이 여는 프로젝트. `key`는 글씨체 ID이거나 debug 비교용 [RULE]이다. 글씨체마다 저장소가 따로라서 한 번 연 프로젝트는
     * 닫기 전까지 들고 있는다(작성 화면을 다시 열어도 저장소를 다시 열지 않는다).
     */
    fun project(key: String): CaptureProject = when (key) {
        RULE -> project
        FontLibrary.LEGACY_ID -> ai
        else -> opened.getOrPut(key) {
            val entry = checkNotNull(library[key]) { "없는 글씨체: $key" }
            CaptureProject(File(filesDir, entry.dir), entry.projectId, entry.name, ContextCompat.getMainExecutor(this), SampleSpec.aiReferences)
        }
    }

    /** 규칙 기반 비교 프로젝트가 아닌 기본 AI 흐름인지. */
    fun isAi(key: String) = key != RULE

    /**
     * 글씨체 이름을 바꾼다. 폰트 안의 이름은 만들 때 정해지므로 이미 만든 글씨체는 조합만 다시 해(AI 모델은 돌리지 않는다) 새 이름으로 보관한다.
     * 다시 만들기는 저장 대기 중이면 실패할 수 있다(이름은 이미 바뀌었고 폰트 안 이름은 다음에 만들 때 맞춰진다). 결과는 [onRebuilt]로 알린다.
     */
    fun renameFont(id: String, name: String, onRebuilt: (GeneratedFont?) -> Unit = {}) {
        val done = library[id]?.isDone == true
        library.update(id) { it.copy(name = name) }
        if (!done || id == RULE) return onRebuilt(null)
        // 이름을 연달아 바꾸거나 다시 만드는 동안 지우면, 늦게 온 옛 결과가 새 상태를 덮거나 지운 글씨체의 파일을 되살리지 않게 한다.
        val ticket = (renameTickets[id] ?: 0) + 1
        renameTickets[id] = ticket
        project(id).saveQueue.rebuildComposed(name) { result ->
            if (library[id] == null || renameTickets[id] != ticket) return@rebuildComposed onRebuilt(null)
            result.onSuccess { font ->
                val mapped = font.report?.mapped ?: font.ai?.mapped
                if (mapped != null) library.saveTtf(id, font.data, mapped.codePointCount(0, mapped.length))
            }
            onRebuilt(result.getOrNull())
        }
    }

    /** 글씨체를 지운다. 저장소를 먼저 닫아야 배타 잠금이 풀린다. */
    fun deleteFont(id: String) {
        (if (id == FontLibrary.LEGACY_ID) ai else opened.remove(id))?.saveQueue?.close()
        library.delete(id)
    }

    /**
     * 미리보기 화면에 넘길 생성 결과. 폰트 바이트가 Intent 크기 한도를 넘을 수 있어 프로세스 안에서 건넨다.
     * 프로세스가 다시 시작되면 비어 있고, 미리보기는 닫힌다(작성 화면에서 다시 만들면 된다).
     */
    var preview: GeneratedFont? = null

    /** 검수 화면(`ReviewActivity`)이 보여 줄 글자(코드 포인트 순). 프로세스가 다시 시작되면 비고, 검수 화면은 닫힌다. */
    var reviewChars: String? = null

    companion object {
        /** 화면 Intent: 열 프로젝트(글씨체 ID 또는 [RULE]). 화면을 다시 만들어도 Intent에 남는다. */
        const val EXTRA_PROJECT = "project"
        /** debug 전용 규칙 기반 236자 프로젝트의 키. */
        const val RULE = "rule"
    }
}
