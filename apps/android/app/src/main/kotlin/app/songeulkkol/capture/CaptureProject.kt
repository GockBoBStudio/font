package app.songeulkkol.capture

import java.io.File
import java.util.concurrent.Executor

/**
 * 프로젝트 하나의 작성 상태. 저장 큐와 세션은 화면이 아니라 프로젝트 단위로 산다.
 * 작성 화면을 다시 열어도 저장소를 다시 열지 않고(배타 잠금 충돌 없음) 세션 상태가 유지된다.
 */
class CaptureProject(
    rootDir: File,
    projectId: String,
    projectName: String,
    main: Executor,
    samples: List<SampleSpec> = SampleSpec.standard,
) {
    private val mainSession = CaptureSession(samples)

    /** 지금 작성 중인 세션. 글자 고치기 중에는 고칠 글자 하나만 든 세션이다([beginFix]). */
    var session: CaptureSession = mainSession
        private set
    val isFixing: Boolean get() = session !== mainSession
    val saveQueue = SaveQueue(rootDir, projectId, projectName, main)
    private var isRestored = false

    /** 앱 실행 후 처음 한 번 저장소에서 세션을 복원한다. 이후 호출은 바로 완료된다. main에서 부른다. */
    fun restoreIfNeeded(completion: (Result<Unit>) -> Unit) {
        if (isRestored) return completion(Result.success(Unit))
        saveQueue.loadResumeState { result ->
            completion(
                result.map { state ->
                    if (!isRestored) {
                        mainSession.restore(state)
                        isRestored = true
                    }
                },
            )
        }
    }

    /**
     * 글자 고치기: `character`를 새 표본 ID로 다시 쓰는 세션으로 바꾼다. 이전에 쓴 표본은 그대로 남고, 슬롯마다 가장 나중에 쓴 표본이
     * 조합에 쓰인다. 음절이 아니면 `false`. 진행 중이던 고치기가 있으면 그 세션을 버리고 새로 시작한다.
     */
    fun beginFix(character: Char, now: Long = System.currentTimeMillis()): Boolean = beginFix(listOf(character), "고치기", now)

    /**
     * 「써 주세요」: 여러 글자를 차례로 쓰는 고치기 세션. 글자마다 새 표본 ID라 [beginFix]와 같이 슬롯 원본을 새로 쓴 것으로 바꾼다.
     * 하나라도 음절이 아니거나 목록이 비면 `false`이고 세션은 바뀌지 않는다.
     */
    fun beginFix(characters: List<Char>, groupLabel: String, now: Long = System.currentTimeMillis()): Boolean {
        val specs = characters.distinct().map { c ->
            val base = SampleSpec.of(c, groupLabel) ?: return false
            base.copy(sampleId = "fix-%04X-%d".format(c.code, now))
        }
        if (specs.isEmpty()) return false
        session = CaptureSession(specs)
        return true
    }

    /** 고치기를 마치고 원래 작성 세션으로 돌아간다. */
    fun endFix() {
        session = mainSession
    }
}
