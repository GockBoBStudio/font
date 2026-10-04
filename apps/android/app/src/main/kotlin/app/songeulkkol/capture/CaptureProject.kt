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
    /** 진행 상태가 바뀔 때마다 부른다(홈 카드가 「검수 중」 같은 상태를 보이려고 미러한다). */
    private val onProgress: (Progress) -> Unit = {},
) {
    private val mainSession = CaptureSession(samples)

    /** 지금 작성 중인 세션. 글자 고치기 중에는 고칠 글자 하나만 든 세션이다([beginFix]). */
    var session: CaptureSession = mainSession
        private set
    val isFixing: Boolean get() = session !== mainSession
    val saveQueue = SaveQueue(rootDir, projectId, projectName, main)
    private var isRestored = false

    /** 앱이 종료돼도 이어 할 수 있게 저장소에 적어 둔 단계(`Progress`). 복원이 끝나면 저장된 값이다. */
    var progress = Progress()
        private set

    /** 앱을 다시 켠 뒤 처음 복원에서 읽은, 아직 이어 하지 않은 단계. 화면이 다시 만들어져도 한 번만 이어 하게 [takeResumable]이 비운다. */
    private var resumable: Progress? = null

    /** 이어 할 단계를 한 번만 돌려준다(회전 같은 화면 재생성에서 생성·조합이 또 돌지 않게). 없으면 `null`. */
    fun takeResumable(): Progress? = resumable.also { resumable = null }

    /** 단계를 바꾸고 저장한다. 저장 큐에서 차례로 쓴다. */
    fun setProgress(next: Progress) {
        progress = next
        saveQueue.saveProgress(next)
        onProgress(next)
    }

    /**
     * 앱 실행 후 처음 한 번 저장소에서 세션을 복원한다. 이후 호출은 바로 완료된다. main에서 부른다.
     * 다시 쓰기 중에 종료됐으면 같은 표본 ID로 다시 쓰기 세션도 되살린다(이미 쓴 획은 저장소에 있다).
     */
    fun restoreIfNeeded(completion: (Result<Unit>) -> Unit) {
        if (isRestored) return completion(Result.success(Unit))
        saveQueue.loadResumeState { result ->
            saveQueue.loadProgress { saved ->
                completion(
                    result.map { state ->
                        if (!isRestored) {
                            mainSession.restore(state)
                            progress = saved
                            resumable = saved
                            // 다시 쓰기 목록을 되살리지 못하면 홈 카드가 계속 「이어서 하기」로 남지 않게 단계를 되돌린다.
                            val fixing = saved.stage == Stage.FIXING || saved.stage == Stage.FINISHING
                            if (fixing && saved.fix?.let { restoreFix(it, state) } != true) {
                                resumable = null
                                setProgress(Progress())
                            }
                            isRestored = true
                        }
                    },
                )
            }
        }
    }

    private fun restoreFix(fix: FixPlan, state: uniffi.mobile_bridge.ResumeState): Boolean {
        val specs = fix.characters.toList().mapIndexedNotNull { i, c ->
            SampleSpec.of(c, fix.groupLabel)?.copy(sampleId = fix.sampleIds.getOrNull(i) ?: return false)
        }
        if (specs.size != fix.sampleIds.size) return false
        session = CaptureSession(specs).apply { restore(state) }
        return true
    }

    /**
     * 글자 고치기: `character`를 새 표본 ID로 다시 쓰는 세션으로 바꾼다. 이전에 쓴 표본은 그대로 남고, 슬롯마다 가장 나중에 쓴 표본이
     * 조합에 쓰인다. 음절이 아니면 `false`. 진행 중이던 고치기가 있으면 그 세션을 버리고 새로 시작한다.
     */
    fun beginFix(character: Char, now: Long = System.currentTimeMillis()): Boolean = beginFix(listOf(character), "고치기", now = now)

    /**
     * 「써 주세요」: 여러 글자를 차례로 쓰는 고치기 세션. 글자마다 새 표본 ID라 [beginFix]와 같이 슬롯 원본을 새로 쓴 것으로 바꾼다.
     * 하나라도 음절이 아니거나 목록이 비면 `false`이고 세션은 바뀌지 않는다.
     * [review]는 검수에서 시작할 때 그 화면에서 고른 조각이다. 진행 상태에 남겨 두어 다시 쓰기를 취소하면 [cancelFix]가 검수로 되돌린다.
     */
    fun beginFix(characters: List<Char>, groupLabel: String, review: List<Int>? = null, now: Long = System.currentTimeMillis()): Boolean {
        val specs = characters.distinct().map { c ->
            val base = SampleSpec.of(c, groupLabel) ?: return false
            base.copy(sampleId = "fix-%04X-%d".format(c.code, now))
        }
        if (specs.isEmpty()) return false
        session = CaptureSession(specs)
        // 앱이 종료돼도 같은 글자·표본 ID로 이어 쓰게 목록을 저장한다.
        setProgress(
            Progress(
                stage = Stage.FIXING,
                selected = review.orEmpty(),
                fix = FixPlan(specs.joinToString("") { it.character }, specs.map { it.sampleId }, groupLabel),
                touched = review != null,
            ),
        )
        return true
    }

    /** 고치기를 마치고 원래 작성 세션으로 돌아간다. */
    fun endFix() {
        session = mainSession
    }

    /**
     * 다시 쓰기를 그만두고 이전 단계로 돌아간다. 검수에서 시작했으면 그때 고른 조각 그대로 검수로, 아니면 이미 만든 폰트([built])가
     * 있을 때 완성으로, 없을 때 작성으로 돌아간다.
     */
    fun cancelFix(built: Boolean) {
        endFix()
        val from = progress.takeIf { it.stage == Stage.FIXING && it.touched }
        setProgress(
            when {
                from != null -> Progress(Stage.REVIEW, selected = from.selected, touched = true)
                built -> Progress(Stage.DONE)
                else -> Progress(Stage.WRITING)
            },
        )
    }
}
