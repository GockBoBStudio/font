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
    samples: List<SampleSpec> = SampleSpec.prototype,
) {
    val session = CaptureSession(samples)
    val saveQueue = SaveQueue(rootDir, projectId, projectName, main)
    private var isRestored = false

    /** 앱 실행 후 처음 한 번 저장소에서 세션을 복원한다. 이후 호출은 바로 완료된다. main에서 부른다. */
    fun restoreIfNeeded(completion: (Result<Unit>) -> Unit) {
        if (isRestored) return completion(Result.success(Unit))
        saveQueue.loadResumeState { result ->
            completion(
                result.map { state ->
                    if (!isRestored) {
                        session.restore(state)
                        isRestored = true
                    }
                },
            )
        }
    }
}
