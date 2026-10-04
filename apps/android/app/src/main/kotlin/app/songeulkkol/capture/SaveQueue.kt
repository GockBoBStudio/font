package app.songeulkkol.capture

import androidx.annotation.VisibleForTesting
import java.io.File
import java.util.UUID
import java.util.concurrent.Executor
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit
import uniffi.ink_contract.Command
import uniffi.ink_contract.CommandEnvelope
import uniffi.ink_contract.Role
import uniffi.ink_contract.Stroke
import uniffi.mobile_bridge.AppliedCommand
import uniffi.mobile_bridge.BridgeException
import uniffi.mobile_bridge.GenerationReport
import uniffi.mobile_bridge.ResumeState
import uniffi.mobile_bridge.SegOutput
import uniffi.mobile_bridge.SampleBitmap
import uniffi.mobile_bridge.SavedStroke
import uniffi.mobile_bridge.StoreHandle
import uniffi.mobile_bridge.schemaVersion

/**
 * 확정 획 저장 전용 직렬 큐. iOS `SaveQueue`와 같은 규칙을 따른다.
 *
 * - 저장소(`StoreHandle`)는 저장 스레드 안에서만 쓴다. 예외는 폰트 생성뿐이며, 별도 생성 스레드에서 `generate`만 부른다
 *   (`StoreHandle`은 스냅샷 읽기·게시 때만 내부 잠금을 잡으므로 그동안 저장이 막히지 않는다).
 * - 입력 콜백·메인 스레드는 `enqueue`로 넣기만 하고 완료를 기다리지 않는다.
 * - 명령은 넣은 순서대로 처리한다. 한 번에 넣은 명령 묶음(한 동작)은 한 트랜잭션으로 함께 커밋되거나 함께 남는다.
 *   실패한 묶음과 그 뒤 묶음은 버리지 않고 남겨 다음 `enqueue`·`flush` 때 다시 시도한다.
 *   예외: 역할 재배정의 대상 획이 없으면(`TargetNotFound`) 다시 시도해도 같으므로 재배정만 버리고 오류를 알린다.
 *   재배정 하나 때문에 새 획이 저장되지 않고 대기열이 막히지 않게 한다.
 * - 원본 첨부 실패는 명령 대기열을 막지 않는다. 별도 목록에 두고 매번 다시 시도한다.
 * - 작업이 남아 있으면 `retryMillis` 뒤에 스스로 다시 시도한다. 입력이 막혀 `enqueue`가 없어도 대기열이 빈다.
 * - 커밋되지 않은 묶음이 [MAX_PENDING_COMMANDS]개 이상이면 `Status.backlogged`다. `enqueue`는 거부하지 않으며,
 *   작성 화면이 다음 입력을 막는다.
 * - 읽기·생성은 명령 대기열이 비어 있을 때만 성공한다. 커밋되지 않은 획이 빠진 결과를 돌려주지 않는다.
 * - 저장소 열기에 실패하면 다음 시도 때 다시 연다.
 * - `requestId`는 넣을 때 정하므로 재시도해도 한 번만 적용된다.
 *
 * 콜백은 모두 `main`에서 호출된다. 앱은 메인 스레드 executor를, 테스트는 즉시 실행 executor를 넘긴다.
 */
class SaveQueue(
    private val rootDir: File,
    private val projectId: String,
    private val projectName: String,
    private val main: Executor,
    /** 테스트에서 실패를 주입할 때만 바꾼다. */
    private val openStore: (String) -> StoreHandle = { StoreHandle.open(it) },
    /** 테스트에서 재시도를 앞당길 때만 바꾼다. */
    private val retryMillis: Long = 1_000,
    /** 저장된 획 중 `roles`의 것만 그린 칸 비트맵(`InkBitmaps.FRAME_SIZE`², 0 검정). Ink 렌더러는 기기에서만 돌아 테스트는 바꿔 넣는다. */
    private val renderBitmap: (List<SavedStroke>, Set<Role>) -> ByteArray = InkBitmaps::render,
) {
    /** `pending`: 커밋되지 않은 묶음과 원본 첨부 대기 수. `backlogged`: 커밋되지 않은 묶음이 한도에 닿았다. 원본 첨부 대기는 세지 않는다(획은 이미 커밋됐다). */
    data class Status(val pending: Int, val revision: ULong, val lastError: String?, val backlogged: Boolean)

    /** 한 사용자 동작이 만든 명령들. 저장소에 한 트랜잭션으로 적용한다. */
    private class PendingBatch(
        val commands: List<Command>,
        /** 묶음 안 `CommitStroke` 획의 원본. 직렬화는 입력 경로가 아니라 저장 스레드에서 한다. */
        val nativeOriginal: (() -> ByteArray)?,
        val requestIds: List<String> = commands.map { UUID.randomUUID().toString() },
    ) {
        /** 역할 재배정을 뺀 묶음. 남은 명령의 요청 ID는 그대로라 이미 적용됐는지 저장소가 알아본다. */
        fun withoutReassign(): PendingBatch {
            val keep = commands.indices.filter { commands[it] !is Command.AssignRoles }
            return PendingBatch(keep.map(commands::get), nativeOriginal, keep.map(requestIds::get))
        }
    }

    /** 공통 획은 커밋됐지만 원본 첨부가 실패한 항목. 직렬화는 한 번만 한다. */
    private class PendingAttachment(val strokeId: String, val data: ByteArray)

    private val queue = Executors.newSingleThreadScheduledExecutor { Thread(it, "songeulkkol-save") }

    /** 생성은 저장 큐를 막지 않도록 따로 돈다. */
    private val generation = Executors.newSingleThreadExecutor { Thread(it, "songeulkkol-generation") }

    // 아래는 queue 안에서만 접근한다.
    private var retry: ScheduledFuture<*>? = null

    /** 아직 저장소에 쓰지 못한 가장 최근 진행 상태. 쓰는 데 성공할 때까지 다음 재시도에서 다시 쓴다. */
    private var pendingProgress: Progress? = null
    private var store: StoreHandle? = null
    private var revision: ULong = 0u
    private val batches = ArrayDeque<PendingBatch>()
    private var attachments = listOf<PendingAttachment>()
    private var commandError: String? = null
    private var attachmentError: String? = null

    /** main 전용. */
    private var lastStatus: Status? = null

    /** 저장 상태 구독. main에서 설정·호출되며, 설정하는 즉시 마지막 상태를 한 번 전달한다. */
    var onStatus: ((Status) -> Unit)? = null
        set(value) {
            field = value
            lastStatus?.let { value?.invoke(it) }
        }

    init {
        queue.execute { drain() }
    }

    fun enqueue(command: Command, nativeOriginal: (() -> ByteArray)? = null) = enqueue(listOf(command), nativeOriginal)

    /** 한 동작의 명령들을 함께 저장한다. 중간에 멈춰도 일부만 저장되지 않는다. */
    fun enqueue(commands: List<Command>, nativeOriginal: (() -> ByteArray)? = null) {
        if (commands.isEmpty()) return
        val pending = PendingBatch(commands, nativeOriginal)
        queue.execute {
            batches.addLast(pending)
            drain()
        }
    }

    /** 대기 작업을 다시 시도한다. 화면을 떠날 때 호출한다. `completion`은 남은 작업 수와 함께 main에서 호출된다. */
    fun flush(completion: ((Int) -> Unit)? = null) {
        queue.execute {
            drain()
            val pending = batches.size + attachments.size
            completion?.let { main.execute { it(pending) } }
        }
    }

    /** 진행 상태를 저장한다(`Progress`). 저장 큐에서 차례로 쓰므로 호출한 순서대로 남는다. 실패해도 하던 일은 막지 않는다. */
    fun saveProgress(progress: Progress) {
        queue.execute {
            pendingProgress = progress
            writeProgress()
            scheduleRetry()
        }
    }

    /**
     * 보관한 진행 상태를 쓴다. 저장소만 열려 있으면 되므로(대기 중인 획 명령이 남아 있어도) `settledStore`가 아니라 열기만 한다.
     * 실패하면 값을 남겨 두어 재시도(`scheduleRetry`)가 다시 쓴다. 더 새 값이 그사이 들어왔으면 그것을 남긴다. queue 안에서만 부른다.
     */
    private fun writeProgress() {
        val progress = pendingProgress ?: return
        val store = openStoreIfNeeded() ?: return
        if (runCatching { store.setProgress(projectId, progress.encode()) }.isSuccess && pendingProgress === progress) pendingProgress = null
    }

    /** 저장한 진행 상태. 없거나 못 읽으면 아무것도 하지 않던 상태다. */
    fun loadProgress(completion: (Progress) -> Unit) =
        read({ store -> Progress.decode(store.progress(projectId)) }, { completion(it.getOrDefault(Progress())) })

    /** 대기 작업을 먼저 처리한 뒤 이어 쓰기 상태를 읽는다. */
    fun loadResumeState(completion: (Result<ResumeState>) -> Unit) =
        read({ store -> store.resumeState(projectId) }, completion)

    /**
     * 대기 작업을 먼저 처리한 뒤 표본 하나의 획을 원본과 함께 읽는다.
     * `transform`은 저장 스레드에서 실행되므로 원본 디코딩 같은 무거운 변환을 메인 스레드 밖에서 끝낼 수 있다.
     */
    fun <T> loadSample(sampleId: String, transform: (List<SavedStroke>) -> T, completion: (Result<T>) -> Unit) =
        read({ store -> transform(store.sampleStrokes(projectId, sampleId)) }, completion)

    private fun <T> read(body: (StoreHandle) -> T, completion: (Result<T>) -> Unit) {
        queue.execute {
            drain()
            val result = runCatching { body(settledStore()) }
            main.execute { completion(result) }
        }
    }

    /**
     * 대기 명령을 모두 커밋한 뒤 그 리비전의 획으로 폰트를 만든다.
     * 생성 중 획이 더 커밋되면 결과는 게시되지 않고 `BridgeException.Superseded`가 된다.
     */
    fun generate(family: String, completion: (Result<GeneratedFont>) -> Unit) {
        queue.execute {
            drain()
            val store = try {
                settledStore()
            } catch (e: SaveQueueException) {
                main.execute { completion(Result.failure(e)) }
                return@execute
            }
            generation.execute {
                val result = runCatching {
                    val r = store.generate(projectId, family)
                    GeneratedFont(r.ttf, r.revision, r.report)
                }
                main.execute { completion(result) }
            }
        }
    }

    /**
     * 대기 명령을 모두 커밋한 뒤 그 리비전에 쓴 음절을 TTF로 만들어 `request`(AI 생성: 기기 안 `DmFontGenerator`, debug 비교는 서버)에 넘기고,
     * 돌려받은 글자 이미지로 폰트를 만든다(TODO 0단계). `request`는 생성 스레드에서 불리며 오래 걸릴 수 있다.
     * 그사이 획이 더 커밋되면 결과는 게시되지 않고 `BridgeException.Superseded`가 된다.
     *
     * [generateComposed]는 이미지를 통째로 폰트로 만들지 않고, 쓴 획을 우선하고 빠진 슬롯만 AI 글자에서 뗀 조각으로 채운
     * 조합 폰트를 만든다(`buildComposedFont`). 이때 `GeneratedFont.report`에 슬롯 출처가 담긴다.
     */
    fun generateAi(family: String, request: (ByteArray) -> ByteArray, completion: (Result<GeneratedFont>) -> Unit) =
        generateAi(family, request, composed = false, completion)

    /** [generateAi]와 같되 조합 폰트를 만든다. */
    fun generateComposed(family: String, request: (ByteArray) -> ByteArray, completion: (Result<GeneratedFont>) -> Unit) =
        generateAi(family, request, composed = true, completion)

    private fun generateAi(
        family: String,
        request: (ByteArray) -> ByteArray,
        composed: Boolean,
        completion: (Result<GeneratedFont>) -> Unit,
    ) {
        queue.execute {
            drain()
            val store = try {
                settledStore()
            } catch (e: SaveQueueException) {
                main.execute { completion(Result.failure(e)) }
                return@execute
            }
            generation.execute {
                val started = System.nanoTime()
                val result = runCatching {
                    val written = store.writtenFont(projectId)
                    val requested = System.nanoTime()
                    val response = request(written.ttf)
                    val built = System.nanoTime()
                    val ttf: ByteArray
                    val revision: ULong
                    val mapped: String
                    val report: GenerationReport?
                    if (composed) {
                        val r = store.buildComposedFont(projectId, family, written.revision, response)
                        ttf = r.ttf; revision = r.revision; mapped = r.report.mapped; report = r.report
                    } else {
                        val r = store.buildAiFont(projectId, family, written.revision, response)
                        ttf = r.ttf; revision = r.revision; mapped = r.mapped; report = null
                    }
                    val done = System.nanoTime()
                    GeneratedFont(
                        ttf,
                        revision,
                        report,
                        ai = AiSummary(mapped, (done - started) / 1e9, (built - requested) / 1e9, (done - built) / 1e9),
                    )
                }
                main.execute { completion(result) }
            }
        }
    }

    /**
     * [generateComposed]의 분할 모델 판. 응답의 계획 음절(쓴 획이 못 채운 슬롯을 한꺼번에 덮는 최소 음절)을 `segment`(분할 모델)에 돌려
     * 슬롯마다 계획이 정한 음절의 조각을 그대로 쓴다(일치도 판정 없음, 검수는 사용자가 한다). 조각을 못 뗀 슬롯은 `GeneratedFont.askSlots`다
     * (`segPlan` → 묶음별 `SegSession.inputs` → `buildComposedFontSeg`).
     */
    fun generateComposedSeg(
        family: String,
        request: (ByteArray) -> ByteArray,
        segment: (response: ByteArray, codepoints: List<UInt>) -> List<SegOutput>,
        completion: (Result<GeneratedFont>) -> Unit,
    ) {
        queue.execute {
            drain()
            val store = try {
                settledStore()
            } catch (e: SaveQueueException) {
                main.execute { completion(Result.failure(e)) }
                return@execute
            }
            generation.execute {
                val started = System.nanoTime()
                val result = runCatching {
                    // 화면에 그린 그대로(필압 굵기 포함)의 비트맵이 AI 입력과 쓴 슬롯 윤곽이 된다.
                    val bitmaps = inkBitmaps(store)
                    val input = store.aiInput(projectId, bitmaps)
                    val requested = System.nanoTime()
                    val response = request(input.input)
                    val built = System.nanoTime()
                    val outputs = segment(response, store.segPlan(projectId, response))
                    val r = store.buildComposedFontSeg(projectId, family, input.revision, response, outputs, bitmaps)
                    val done = System.nanoTime()
                    GeneratedFont(
                        r.generation.ttf,
                        r.generation.revision,
                        r.generation.report,
                        ai = AiSummary(r.generation.report.mapped, (done - started) / 1e9, (built - requested) / 1e9, (done - built) / 1e9),
                        askSlots = r.askSlots,
                    )
                }
                main.execute { completion(result) }
            }
        }
    }

    /**
     * 글자 고치기: 대기 명령을 모두 커밋한 뒤 보관한 AI 응답과 현재 활성 획으로 조합만 다시 한다(`rebuildComposedFont`).
     * 기기 안 모델은 다시 돌리지 않는다. 그사이 획이 더 커밋되면 결과는 게시되지 않고 `BridgeException.Superseded`가 된다.
     * 조합 폰트는 모두 쓴 슬롯을 화면 비트맵(필압 굵기 포함)에서 딴다. 만들 때와 다시 만들 때 굵기가 어긋나지 않게 한다.
     */
    fun rebuildComposed(family: String, completion: (Result<GeneratedFont>) -> Unit) {
        queue.execute {
            drain()
            val store = try {
                settledStore()
            } catch (e: SaveQueueException) {
                main.execute { completion(Result.failure(e)) }
                return@execute
            }
            generation.execute {
                val started = System.nanoTime()
                val result = runCatching {
                    val r = store.rebuildComposedFont(projectId, family, inkBitmaps(store))
                    GeneratedFont(r.ttf, r.revision, r.report, ai = AiSummary(r.report.mapped, (System.nanoTime() - started) / 1e9))
                }
                main.execute { completion(result) }
            }
        }
    }

    /** 활성 획이 있는 표본·역할마다 한 장씩 Ink 렌더러로 그린 비트맵. 생성 스레드에서 부른다(저장소 읽기만 한다). */
    private fun inkBitmaps(store: StoreHandle): List<SampleBitmap> {
        val rolesBySample = LinkedHashMap<String, MutableSet<Role>>()
        for (stroke in store.activeStrokes(projectId)) rolesBySample.getOrPut(stroke.sampleId) { linkedSetOf() }.add(stroke.role)
        return rolesBySample.flatMap { (sampleId, roles) ->
            val saved = store.sampleStrokes(projectId, sampleId)
            roles.map { role -> SampleBitmap(sampleId, role, renderBitmap(saved, setOf(role))) }
        }
    }

    /**
     * 마지막 고치기 되돌리기: 마지막 고치기 세션(`fix-<코드포인트>-<시각>` 중 시각이 가장 큰 표본들)에서 쓴 획을 모두 끄고 조합만 다시 한다.
     * 이전 표본은 활성으로 남아 있으므로 그 글자는 직전 고치기(없으면 처음 쓴 것, 그것도 없으면 AI 조각)로 돌아간다.
     * 되돌릴 고치기가 없으면 [SaveQueueException.NothingToUndo]. 결과의 `characters`는 되돌린 글자다.
     * 획을 끈 뒤 조합이 실패하면 [SaveQueueException]이 아닌 예외로 끝난다. 이때 획은 이미 꺼져 있으니 호출한 쪽이 [rebuildComposed]로 다시 만든다.
     */
    fun undoLastFix(family: String, completion: (Result<UndoneFix>) -> Unit) {
        queue.execute {
            drain()
            val undo = try {
                val store = settledStore()
                lastFix(store.activeStrokes(projectId)) ?: throw SaveQueueException.NothingToUndo()
            } catch (e: Exception) {
                main.execute { completion(Result.failure(e)) }
                return@execute
            }
            // 일반 저장 경로로 커밋한다(한 묶음이라 함께 적용되거나 함께 남는다).
            val pending = PendingBatch(undo.strokeIds.map { Command.UndoStroke(it) }, null)
            batches.addLast(pending)
            drain()
            val store = try {
                settledStore()
            } catch (e: SaveQueueException) {
                // 커밋하지 못한 되돌리기는 실패로 알렸으니 큐에서 뺀다(나중에 조용히 적용돼 한 단계 더 되돌려지지 않게).
                batches.remove(pending)
                main.execute { completion(Result.failure(e)) }
                return@execute
            }
            generation.execute {
                val started = System.nanoTime()
                val result = runCatching {
                    val r = store.rebuildComposedFont(projectId, family, inkBitmaps(store))
                    UndoneFix(
                        GeneratedFont(r.ttf, r.revision, r.report, ai = AiSummary(r.report.mapped, (System.nanoTime() - started) / 1e9)),
                        undo.characters,
                    )
                }
                main.execute { completion(result) }
            }
        }
    }

    /** 되돌릴 마지막 고치기의 글자. 고친 적이 없으면 `null`. 저장 대기 명령을 먼저 처리한다. */
    fun lastFixCharacters(completion: (Result<String?>) -> Unit) =
        read({ store -> lastFix(store.activeStrokes(projectId))?.characters }, completion)

    /** 검수 글자(코드 포인트 순). 조각을 새로 맞춘 조합 글자다(`StoreHandle.reviewChars`). 저장 대기 명령을 먼저 처리한다. */
    fun reviewChars(completion: (Result<String>) -> Unit) =
        read({ store -> store.reviewChars(projectId).joinToString("") { String(Character.toChars(it.toInt())) } }, completion)

    /** 검수에서 고른 글자 [touched]의 초·중·종성 조각을 만든 글자, 곧 다시 쓸 글자(`StoreHandle.rewriteChars`). */
    fun rewriteChars(touched: String, completion: (Result<String>) -> Unit) = read({ store ->
        val cps = touched.codePoints().toArray().map { it.toUInt() }
        store.rewriteChars(projectId, cps).joinToString("") { String(Character.toChars(it.toInt())) }
    }, completion)

    /** 검수에서 고른 조각([slotIds], `slotIdsOf`의 번호)만 만든 글자, 곧 다시 쓸 글자(`StoreHandle.rewriteSlots`). 고르지 않은 부분의 출처는 넣지 않는다. */
    fun rewriteSlots(slotIds: List<Int>, completion: (Result<String>) -> Unit) = read({ store ->
        store.rewriteSlots(projectId, slotIds.map { it.toUInt() }).joinToString("") { String(Character.toChars(it.toInt())) }
    }, completion)

    /** 검수용 역할별 폰트(초성·중성·종성 순 TTF). 없으면 빈 목록이다(`StoreHandle.reviewRoleFonts`). */
    fun reviewRoleFonts(completion: (Result<List<ByteArray>>) -> Unit) = read({ store -> store.reviewRoleFonts(projectId) }, completion)

    /** 모든 명령이 커밋된 저장소. queue 안에서만 부른다. */
    private fun settledStore(): StoreHandle {
        val store = store ?: throw SaveQueueException.StoreUnavailable()
        if (batches.isNotEmpty()) throw SaveQueueException.PendingCommands(batches.size)
        return store
    }

    /** 테스트용: 지금까지 넣은 작업이 끝날 때까지 기다린다. 메인 스레드 입력 경로에서 부르지 않는다. */
    @VisibleForTesting
    fun waitUntilIdle() {
        queue.submit {}.get()
    }

    /** 저장소를 닫고 스레드를 멈춘다. 글씨체를 지울 때와 같은 저장소를 다시 여는 테스트에서 쓴다. 닫은 뒤에는 이 큐를 쓰지 않는다. */
    fun close() {
        queue.submit {
            retry?.cancel(false)
            retry = null
            writeProgress()
            store?.close()
            store = null
        }.get()
        queue.shutdown()
        generation.shutdown()
    }

    private fun drain() {
        try {
            val store = openStoreIfNeeded() ?: return
            commandError = null
            while (batches.isNotEmpty()) {
                val pending = batches.first()
                try {
                    val applied = apply(pending, store)
                    batches.removeFirst()
                    // 묶음은 함께 적용되므로 중복 여부도 모두 같다.
                    val commit = pending.commands.filterIsInstance<Command.CommitStroke>().firstOrNull()
                    if (commit != null && pending.nativeOriginal != null && !applied.first().duplicate) {
                        // 원본 직렬화가 실패해도 공통 획은 이미 커밋됐다. 원본만 없는 것으로 둔다.
                        runCatching(pending.nativeOriginal).onSuccess {
                            attachments = attachments + PendingAttachment(commit.stroke.strokeId, it)
                        }
                    }
                } catch (e: BridgeException.TargetNotFound) {
                    commandError = describe(e)
                    // 다시 시도해도 같은 결과다. 역할 재배정 때문이면 재배정만 버리고 나머지(새 획 저장)는 살린다.
                    val reduced = pending.withoutReassign()
                    if (reduced.commands.size == pending.commands.size) break
                    batches.removeFirst()
                    if (reduced.commands.isNotEmpty()) batches.addFirst(reduced)
                } catch (e: Exception) {
                    commandError = describe(e)
                    break
                }
            }
            retryAttachments(store)
        } finally {
            report()
            writeProgress()
            scheduleRetry()
        }
    }

    /** 남은 작업이 있으면 한 번만 예약한다. queue 안에서만 부른다. */
    private fun scheduleRetry() {
        if (retry != null || (batches.isEmpty() && attachments.isEmpty() && pendingProgress == null)) return
        retry = queue.schedule({
            retry = null
            drain()
        }, retryMillis, TimeUnit.MILLISECONDS)
    }

    /** 원본 첨부 실패는 공통 획 커밋을 되돌리지 않는다. 실패한 첨부만 남겨 다음에 다시 시도한다. */
    private fun retryAttachments(store: StoreHandle) {
        attachmentError = null
        attachments = attachments.filter { item ->
            try {
                store.attachNativeOriginal(projectId, item.strokeId, item.data)
                false
            } catch (e: Exception) {
                attachmentError = "원본 " + describe(e)
                true
            }
        }
    }

    /** 묶음의 봉투는 리비전을 하나씩 늘려 만든다(저장소가 명령마다 리비전을 올린다). */
    private fun apply(batch: PendingBatch, store: StoreHandle): List<AppliedCommand> {
        fun envelopes(revision: ULong) = batch.commands.mapIndexed { i, command ->
            CommandEnvelope(schemaVersion(), projectId, revision + i.toULong(), batch.requestIds[i], command)
        }
        val applied = try {
            store.applyAll(envelopes(revision))
        } catch (e: BridgeException.StaleRevision) {
            // 저장 주체는 이 큐 하나뿐이므로 보통 일어나지 않는다. 현재 리비전으로 한 번만 다시 시도한다.
            revision = store.revision(projectId)
            store.applyAll(envelopes(revision))
        }
        revision = applied.last().revision
        return applied
    }

    private fun openStoreIfNeeded(): StoreHandle? {
        store?.let { return it }
        return try {
            rootDir.mkdirs()
            val opened = openStore(rootDir.path)
            try {
                opened.createProjectIfMissing(projectId, projectName)
                revision = opened.revision(projectId)
            } catch (e: Exception) {
                // 배타 잠금을 쥔 채 버리면 GC 전까지 다시 열 수 없다.
                opened.close()
                throw e
            }
            store = opened
            opened
        } catch (e: Exception) {
            commandError = describe(e)
            null
        }
    }

    private fun report() {
        val status = Status(
            batches.size + attachments.size, revision, commandError ?: attachmentError,
            backlogged = batches.size >= MAX_PENDING_COMMANDS,
        )
        main.execute {
            lastStatus = status
            onStatus?.invoke(status)
        }
    }

    /** 오류 메시지에 획·파일 내용을 넣지 않는다. */
    private fun describe(e: Exception): String = when (e) {
        is BridgeException.StaleRevision -> "리비전 불일치 (${e.expected} ≠ ${e.actual})"
        is BridgeException.TargetNotFound -> "저장 실패: 대상 획 없음"
        is BridgeException.Store -> "저장 실패: ${e.detail}"
        else -> "저장 실패: ${e.javaClass.simpleName}"
    }

    companion object {
        /**
         * 평소 대기량은 0~1이다. 저장이 계속 실패할 때 잃을 수 있는 획을 두 음절 정도로 묶는다.
         * 묶음 수로 센다. 획 하나의 저장과 역할 재배정은 한 묶음이라 대략 획 수다. iOS와 같은 값·기준.
         */
        const val MAX_PENDING_COMMANDS = 20
    }
}

/** 생성·검증을 통과한 폰트. 저장소 파일은 다음 생성 때 교체되므로 바이트를 들고 다닌다. */
class GeneratedFont(
    val data: ByteArray,
    /** 생성에 쓴 스냅샷의 리비전. */
    val revision: ULong,
    /** 조합의 보고(슬롯 출처 포함). AI 이미지만으로 만든 폰트면 `null`. */
    val report: GenerationReport?,
    /** AI 생성 결과. 규칙 기반이면 `null`. */
    val ai: AiSummary? = null,
    /** 분할 모델 판에서 AI 조각을 믿지 못해 사용자에게 써 달라고 할 슬롯. 그 판이 아니면 비어 있다. */
    val askSlots: List<String> = emptyList(),
)

/**
 * `mapped`: 만든 음절(코드 포인트 순). `seconds`: 요청부터 폰트 완성까지(생성 포함).
 * `requestSeconds`: 글자 이미지를 받기까지(서버 또는 기기 생성), `buildSeconds`: 윤곽 따기·TTF 조립·게시.
 */
class AiSummary(val mapped: String, val seconds: Double, val requestSeconds: Double = 0.0, val buildSeconds: Double = 0.0)

/** [SaveQueue.undoLastFix]의 결과: 되돌린 뒤 다시 만든 폰트와 되돌린 글자. */
class UndoneFix(val font: GeneratedFont, val characters: String)

/** 마지막 고치기에서 켜져 있는 획의 ID와 그 글자(고친 순서). */
class FixStrokes(val strokeIds: List<String>, val characters: String)

private val FIX_SAMPLE = Regex("fix-([0-9A-F]{4})-(\\d+)")

/**
 * 활성 획 중 마지막 고치기를 찾는다. 고치기 표본은 `fix-<코드포인트 16진 4자리>-<시작 시각>`이고, 한 세션(「써 주세요」 포함)의
 * 표본은 같은 시각을 쓰므로 시각이 가장 큰 표본들이 마지막 고치기다. 고친 적이 없으면 `null`.
 */
fun lastFix(active: List<Stroke>): FixStrokes? {
    val fixes = active.mapNotNull { stroke ->
        val m = FIX_SAMPLE.matchEntire(stroke.sampleId) ?: return@mapNotNull null
        Triple(m.groupValues[2].toLong(), m.groupValues[1].toInt(16), stroke)
    }
    val latest = fixes.maxOfOrNull { it.first } ?: return null
    val last = fixes.filter { it.first == latest }
    val characters = last.map { it.second }.distinct().joinToString("") { String(Character.toChars(it)) }
    return FixStrokes(last.map { it.third.strokeId }, characters)
}

sealed class SaveQueueException : Exception() {
    /** 되돌릴 고치기가 없다. */
    class NothingToUndo : SaveQueueException()

    class StoreUnavailable : SaveQueueException()

    /** 아직 커밋되지 않은 명령이 있어 저장소 내용이 화면 상태와 다르다. */
    class PendingCommands(val count: Int) : SaveQueueException()
}
