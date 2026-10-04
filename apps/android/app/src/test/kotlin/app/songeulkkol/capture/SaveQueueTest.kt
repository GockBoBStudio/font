package app.songeulkkol.capture

import java.io.File
import java.nio.file.Files
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ExecutionException
import java.util.concurrent.Executor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import uniffi.ink_contract.Command
import uniffi.ink_contract.Role
import uniffi.ink_contract.RoleAssignment
import uniffi.ink_contract.Stroke
import uniffi.mobile_bridge.BridgeException
import uniffi.mobile_bridge.NoHandle
import uniffi.mobile_bridge.SavedStroke
import uniffi.mobile_bridge.StoreHandle

/** 실제 Rust 저장소(호스트 라이브러리)까지 통과하는 통합 테스트. iOS `SaveQueueIntegrationTests`와 같은 시나리오. */
class SaveQueueTest {
    private val root: File = Files.createTempDirectory("savequeue").toFile()
    private val queues = mutableListOf<SaveQueue>()

    /** 콜백을 저장·생성 스레드에서 바로 부른다. */
    private val immediate = Executor { it.run() }

    @After
    fun tearDown() {
        queues.forEach { runCatching { it.close() } }
        root.deleteRecursively()
    }

    private fun queue(openStore: ((String) -> StoreHandle)? = null, retryMillis: Long = 1_000) =
        SaveQueue(root, "prototype", "테스트", immediate, openStore ?: { StoreHandle.open(it) }, retryMillis, ::fakeBitmap)
            .also { queues += it }

    /** Ink 렌더러는 네이티브라 JVM에서 못 돌린다. 그릴 획이 있으면 칸 안에 검은 사각형 하나를 그린 비트맵을 돌려준다. */
    private fun fakeBitmap(saved: List<uniffi.mobile_bridge.SavedStroke>, roles: Set<uniffi.ink_contract.Role>): ByteArray {
        val size = InkBitmaps.FRAME_SIZE
        val pixels = ByteArray(size * size) { 255.toByte() }
        if (saved.any { it.stroke.role in roles }) {
            for (y in 100 until 200) for (x in 100 until 200) pixels[y * size + x] = 0
        }
        return pixels
    }

    private fun <T> await(start: ((Result<T>) -> Unit) -> Unit): T {
        val future = CompletableFuture<T>()
        start { r -> r.fold(future::complete, future::completeExceptionally) }
        return try {
            future.get(10, TimeUnit.SECONDS)
        } catch (e: ExecutionException) {
            throw e.cause!!
        }
    }

    private fun settledStatus(queue: SaveQueue): SaveQueue.Status? {
        val latest = AtomicReference<SaveQueue.Status?>()
        queue.onStatus = { latest.set(it) }
        queue.waitUntilIdle()
        return latest.get()
    }

    private fun active(queue: SaveQueue): List<Stroke> = await { queue.loadResumeState(it) }.active

    private fun sample(queue: SaveQueue, sampleId: String): List<SavedStroke> = await { queue.loadSample(sampleId, { it }, it) }

    /** 확정 콜백과 같은 경로: 세션이 명령을 만들고 원본 직렬화는 저장 스레드에 맡긴다. 역할 재배정도 한 묶음으로 넣는다. */
    private fun CaptureSession.writeTo(queue: SaveQueue, vararg xy: Pair<Number, Number>) {
        queue.enqueue(commitStroke(*xy).commands) { byteArrayOf(1, 2, 3) }
    }

    private fun CaptureSession.skipTo(character: String) {
        while (currentSample.character != character) nextSample(force = true)
    }

    /** '각'을 한 번에 쓴다: ㄱ, ㅏ 두 획, 받침 ㄱ. */
    private fun CaptureSession.writeGak(queue: SaveQueue) {
        writeTo(queue, 120 to 220, 250 to 220, 240 to 380)
        writeTo(queue, 360 to 210, 360 to 420)
        writeTo(queue, 360 to 300, 440 to 300)
        writeTo(queue, 180 to 460, 420 to 460, 400 to 580)
    }

    @Test
    fun writesGakThenFixUndoRewriteAndSurvivesReopen() {
        val session = CaptureSession(SampleSpec.prototype).apply { skipTo("각") }
        var queue = queue()
        session.writeGak(queue)

        var strokes = active(queue)
        assertEquals(listOf(Role.L, Role.V, Role.V, Role.T), strokes.map { it.role })
        assertEquals(listOf(0u, 1u, 2u, 3u), strokes.map { it.order })
        assertTrue(strokes.all { it.syllable == 0xAC01u && it.layout.hasFinal })

        // 경계 막대로 곁획을 받침으로 고치면 저장소도 같은 역할이다.
        queue.enqueue(session.setBoundaries(1, 2)!!)
        assertEquals(listOf(Role.L, Role.V, Role.T, Role.T), active(queue).map { it.role })

        // 받침 되돌리기, 글자 다시 쓰기
        queue.enqueue(session.undoLast())
        assertEquals(3, active(queue).size)
        queue.enqueue(session.rewriteSample().first)
        assertTrue(active(queue).isEmpty())
        val revision = settledStatus(queue)!!.revision

        // 저장소를 닫았다 다시 열어도 리비전이 이어진다.
        queue.close()
        queue = queue()
        val status = settledStatus(queue)
        assertEquals(revision, status?.revision)
        assertNull(status?.lastError)
        assertTrue(sample(queue, "sample-AC12").isEmpty())
    }

    /** 뒤 획 때문에 바뀐 앞 획의 역할이 획 저장과 한 묶음으로 저장되고, 되돌리면 되돌아간다. 원본은 새 획에 붙는다. */
    @Test
    fun automaticReassignIsSavedWithStrokeAndUndone() {
        val session = CaptureSession(listOf(SampleSpec.of('값')!!))
        val queue = queue()
        gan.forEach { session.writeTo(queue, *it) }
        assertEquals(listOf(Role.L, Role.L, Role.V, Role.V), active(queue).map { it.role })
        assertEquals(session.currentRoles, active(queue).map { it.role })
        assertEquals("획 4 + 재배정 1: 묶음이어도 명령마다 리비전이 오른다", 5uL, settledStatus(queue)!!.revision)
        assertTrue(sample(queue, "sample-AC12").all { it.nativeOriginal != null })

        val undo = session.undoLast()
        assertEquals(2, undo.size)
        queue.enqueue(undo)
        assertEquals(listOf(Role.L, Role.V, Role.V), active(queue).map { it.role })
    }

    /** 다시 연 세션은 저장된 역할을 고정한다. 새 획이 와도 앞 획은 바뀌지 않는다. */
    @Test
    fun restoredRolesStayPinned() {
        val queue = queue()
        val first = CaptureSession(listOf(SampleSpec.of('값')!!))
        gan.take(2).forEach { first.writeTo(queue, *it) }
        val second = CaptureSession(listOf(SampleSpec.of('값')!!))
        second.restore(await { queue.loadResumeState(it) })
        assertEquals(listOf(Role.L, Role.V), second.currentRoles)
        gan.drop(2).forEach { second.writeTo(queue, *it) }
        // 둘째 획이 중성으로 고정돼 ㅏ(2획) 다음 획은 받침이다.
        assertEquals(listOf(Role.L, Role.V, Role.V, Role.T), second.currentRoles)
        assertEquals(second.currentRoles, active(queue).map { it.role })
    }

    /** 단계 입력으로 역할 순서가 섞인 채 저장된 표본: 복원한 역할은 그대로 두고, 새 획은 그 뒤 역할로 나눈다. */
    @Test
    fun restoredOutOfOrderRolesKeepLabelsAndSplitNewStrokes() {
        val queue = queue()
        val first = CaptureSession(listOf(SampleSpec.of('값')!!))
        val vowel = first.write(*gan[2]).copy(role = Role.V)
        val initial = first.write(*gan[0]).copy(role = Role.L)
        queue.enqueue(listOf(Command.CommitStroke(vowel), Command.CommitStroke(initial)))

        val second = CaptureSession(listOf(SampleSpec.of('값')!!))
        second.restore(await { queue.loadResumeState(it) })
        assertFalse(second.rolesFitBar)
        second.writeTo(queue, at(0.2, 0.7), at(0.2, 0.9), at(0.8, 0.9)) // 받침 ㄴ
        assertEquals(listOf(Role.V, Role.L, Role.T), second.currentRoles)
        assertEquals(second.currentRoles, active(queue).map { it.role })
    }

    /** 묶음은 함께 저장되거나 함께 남는다. 되돌릴 획이 없으면 같은 묶음의 새 획도 저장되지 않고 대기열에 남는다. */
    @Test
    fun failingBatchKeepsAllItsCommands() {
        val queue = queue()
        val stroke = CaptureSession(SampleSpec.prototype).write(*ga[0])
        queue.enqueue(listOf(Command.CommitStroke(stroke), Command.UndoStroke("missing")))
        val status = settledStatus(queue)!!
        assertEquals(0uL, status.revision)
        assertEquals(1, status.pending)
        assertNotNull(status.lastError)
    }

    /** 재배정 대상이 없으면 재배정만 버린다. 같은 묶음의 새 획은 저장되고 대기열이 막히지 않는다. */
    @Test
    fun missingReassignTargetDropsOnlyReassign() {
        val queue = queue()
        val stroke = CaptureSession(SampleSpec.prototype).write(*ga[0])
        val reassign = Command.AssignRoles(stroke.sampleId, listOf(RoleAssignment("missing", Role.V)))
        queue.enqueue(listOf(Command.CommitStroke(stroke), reassign)) { byteArrayOf(1) }
        val status = settledStatus(queue)!!
        assertEquals(1uL, status.revision)
        assertEquals(0, status.pending)
        assertNotNull("버린 재배정을 알린다", status.lastError)
        assertEquals(listOf(stroke), active(queue))
        assertNotNull("원본도 붙는다", sample(queue, stroke.sampleId).single().nativeOriginal)
    }

    @Test
    fun originalSurvivesReopen() {
        var queue = queue()
        CaptureSession(SampleSpec.prototype).writeTo(queue, 120 to 220, 250 to 380)
        settledStatus(queue)
        queue.close()
        queue = queue()
        assertArrayEquals(byteArrayOf(1, 2, 3), sample(queue, "sample-AC00").single().nativeOriginal)
    }

    /** 확정 콜백 전에 예비 점으로 먼저 저장한 획: 원본 없이 공통 획만으로 그대로 읽힌다. */
    @Test
    fun fallbackStrokeWithoutOriginalReadsBackCommonStroke() {
        val session = CaptureSession(SampleSpec.prototype)
        val queue = queue()
        val stroke = session.write(120 to 220, 250 to 220, 240 to 380)
        queue.enqueue(Command.CommitStroke(stroke))
        val saved = sample(queue, stroke.sampleId).single()
        assertNull(saved.nativeOriginal)
        assertEquals(stroke, saved.stroke)
    }

    /** Ink에서 변환한 캔버스 좌표 획으로 Rust 생성 경로가 검증된 TTF를 돌려준다. */
    @Test
    fun generatesFontFromCapturedStrokes() {
        val session = CaptureSession(SampleSpec.prototype).apply { skipTo("각") }
        val queue = queue()
        session.writeGak(queue)

        // 대기 명령을 먼저 커밋하므로 저장이 끝나기를 따로 기다리지 않는다.
        val font = await { queue.generate("테스트", it) }
        assertEquals(settledStatus(queue)!!.revision, font.revision)
        assertEquals("각", font.report!!.mapped)
        assertTrue(font.report!!.writtenUnmapped.isEmpty())
        // TrueType 시그니처(0x00010000)
        assertArrayEquals(byteArrayOf(0, 1, 0, 0), font.data.copyOf(4))
    }

    /**
     * AI 생성: 쓴 음절 TTF를 서버 호출에 넘기고, 응답(글자 이미지 묶음, `font_core::ai_font::parse_images`)으로 만든
     * 폰트를 쓴 리비전으로 돌려준다. 서버 대신 16×16 검은 사각형 하나를 돌려주는 가짜 호출을 쓴다.
     */
    @Test
    fun generateAiSendsWrittenFontAndBuildsResponse() {
        val session = CaptureSession(SampleSpec.prototype).apply { skipTo("각") }
        val queue = queue()
        session.writeGak(queue)

        var sent: ByteArray? = null
        val font = await { queue.generateAi("테스트", { ttf -> sent = ttf; aiResponse('가') }, it) }
        assertArrayEquals(byteArrayOf(0, 1, 0, 0), sent!!.copyOf(4))
        assertEquals(settledStatus(queue)!!.revision, font.revision)
        assertEquals("가", font.ai!!.mapped)
        assertEquals(null, font.report)
        assertArrayEquals(byteArrayOf(0, 1, 0, 0), font.data.copyOf(4))
    }

    /** 조합 경로: 쓴 음절('각')은 그대로 두고 보고서(슬롯 출처)를 함께 돌려준다. */
    @Test
    fun generateAiComposedKeepsWrittenSyllableAndReports() {
        val session = CaptureSession(SampleSpec.prototype).apply { skipTo("각") }
        val queue = queue()
        session.writeGak(queue)

        val font = await { queue.generateComposed("테스트", { aiResponse('가') }, it) }
        assertEquals(settledStatus(queue)!!.revision, font.revision)
        assertTrue(font.report!!.mapped.contains('각'))
        assertEquals(font.report!!.mapped, font.ai!!.mapped)
        assertArrayEquals(byteArrayOf(0, 1, 0, 0), font.data.copyOf(4))
    }

    /** 앱 경로: 쓴 글자를 화면 비트맵으로 그려 AI 입력을 만들고(`aiInput`), 같은 비트맵으로 쓴 슬롯 윤곽을 따서 조합한다. */
    @Test
    fun composedSegUsesBitmapsForTheInputAndTheWrittenSlots() {
        val session = CaptureSession(SampleSpec.prototype).apply { skipTo("각") }
        val queue = queue()
        session.writeGak(queue)

        var sent: ByteArray? = null
        val font = await {
            queue.generateComposedSeg("테스트", { input -> sent = input; aiResponse('가') }, { _, _ -> emptyList() }, it)
        }
        // 입력은 `dm_input.bin`(TTF가 아니다): 참고 수 u32(쓴 음절 '각' 하나)가 맨 앞에 있다.
        assertEquals(1, java.nio.ByteBuffer.wrap(sent!!).order(java.nio.ByteOrder.LITTLE_ENDIAN).int)
        assertEquals(settledStatus(queue)!!.revision, font.revision)
        assertTrue(font.report!!.mapped.contains('각'))
        assertArrayEquals(byteArrayOf(0, 1, 0, 0), font.data.copyOf(4))
    }

    /** 글자 고치기: 보관한 AI 응답으로 모델 없이 조합만 다시 하고, 새 표본으로 쓴 슬롯이 결과 출처가 된다. */
    @Test
    fun rebuildComposedReusesKeptResponseAfterFix() {
        val session = CaptureSession(SampleSpec.prototype).apply { skipTo("각") }
        val queue = queue()
        session.writeGak(queue)
        val first = await { queue.generateComposed("테스트", { aiResponse('가') }, it) }

        val rebuilt = await { queue.rebuildComposed("테스트", it) }
        assertEquals(first.revision, rebuilt.revision)
        assertEquals(first.report!!.aiSlots.size, rebuilt.report!!.aiSlots.size)
        assertEquals(first.report!!.mapped, rebuilt.report!!.mapped)
        assertEquals(rebuilt.report!!.mapped, rebuilt.ai!!.mapped)
    }

    /** 고치기 되돌리기: 마지막 고치기 표본의 획만 끄고 조합을 다시 하며, 이전에 쓴 표본은 그대로 남는다. 고친 적이 없으면 되돌릴 게 없다. */
    @Test
    fun undoLastFixTurnsOffOnlyTheLatestFixAndRebuilds() {
        val session = CaptureSession(SampleSpec.prototype).apply { skipTo("각") }
        val queue = queue()
        session.writeGak(queue)
        val written = active(queue).map { it.strokeId }
        assertEquals(null, await<String?> { queue.lastFixCharacters(it) })
        assertThrows<SaveQueueException.NothingToUndo> { await<UndoneFix> { queue.undoLastFix("테스트", it) } }

        // 같은 글자를 두 번 고친다. 되돌리면 마지막 고치기만 꺼지고 처음 쓴 것과 첫 고치기는 남는다.
        for (now in listOf(1000, 2000)) {
            val fix = CaptureSession(listOf(SampleSpec.of('각', "고치기")!!.copy(sampleId = "fix-AC01-$now")))
            fix.writeGak(queue)
        }
        assertEquals(12, active(queue).size)
        assertEquals("각", await<String?> { queue.lastFixCharacters(it) })

        val undone = await<UndoneFix> { queue.undoLastFix("테스트", it) }
        assertEquals("각", undone.characters)
        assertTrue(undone.font.report!!.mapped.contains('각'))
        val after = active(queue)
        assertEquals(8, after.size)
        assertTrue(after.map { it.sampleId }.toSet().none { it == "fix-AC01-2000" })
        assertTrue(written.all { id -> after.any { it.strokeId == id } })

        // 한 번 더 되돌리면 첫 고치기가 꺼지고 처음 쓴 것만 남는다.
        await<UndoneFix> { queue.undoLastFix("테스트", it) }
        assertEquals(written, active(queue).map { it.strokeId })
        assertEquals(null, await<String?> { queue.lastFixCharacters(it) })
    }

    /** 검수: 글자는 쓴 획으로 정해지고, 고른 글자는 그 조각을 만든 글자 목록이 된다. 고르지 않으면 목록이 없다. */
    @Test
    fun reviewCharsAndRewriteListFollowTheWrittenStrokes() {
        val session = CaptureSession(SampleSpec.prototype).apply { skipTo("각") }
        val queue = queue()
        session.writeGak(queue)
        // 각 하나로는 초·중·종성 자모가 모자라 AI가 만들 글자가 없고, 그래서 검수할 글자도 없다.
        assertEquals("", await<String> { queue.reviewChars(it) })
        // 고른 글자의 조각을 쓴 글자가 곧 다시 쓸 글자다. 고르지 않으면 목록이 없다.
        assertEquals("", await<String> { queue.rewriteChars("", it) })
        assertEquals("각", await<String> { queue.rewriteChars("각", it) })
    }

    /** 검수 조각: 고른 조각(슬롯 번호)만 다시 쓸 글자가 된다. 고르지 않으면 목록이 없고, 역할별 폰트는 만들기 전에는 없다. */
    @Test
    fun rewriteSlotsListsOnlyThePickedPiece() {
        val session = CaptureSession(SampleSpec.prototype).apply { skipTo("각") }
        val queue = queue()
        session.writeGak(queue)
        // 같은 조각이면 글자가 달라도 번호가 같다(갂·낚의 ㄲ).
        val ids = uniffi.mobile_bridge.slotIdsOf(listOf('갂'.code.toUInt(), '낚'.code.toUInt()))
        assertEquals(ids[2], ids[5])
        assertEquals("", await<String> { queue.rewriteSlots(emptyList(), it) })
        // 각의 초성만 고르면 그 조각을 쓴 글자(각)만 다시 쓴다.
        val gak = uniffi.mobile_bridge.slotIdsOf(listOf('각'.code.toUInt()))
        assertEquals("각", await<String> { queue.rewriteSlots(listOf(gak[0]), it) })
        // 만들기 전에는 역할별 폰트가 없다(앱은 글자 전체를 칠한다).
        assertTrue(await<List<ByteArray>> { queue.reviewRoleFonts(it) }.isEmpty())
    }

    /** 진행 상태 저장이 한 번 실패해도 버려지지 않고, 저장소가 돌아오면 스스로 다시 써서 가장 최근 값이 남는다. */
    @Test
    fun failedProgressWriteIsRetriedWithTheLatestValue() {
        val failing = AtomicBoolean(true)
        val queue = queue(openStore = { if (failing.get()) throw BridgeException.Store("locked") else StoreHandle.open(it) }, retryMillis = 50)
        queue.saveProgress(Progress(Stage.GENERATING))
        val fix = FixPlan("뇨봐", listOf("fix-1", "fix-2"), "다시 쓰기")
        queue.saveProgress(Progress(Stage.FIXING, fix = fix))
        failing.set(false)
        var saved = Progress()
        for (i in 0 until 40) {
            saved = await<Progress> { done -> queue.loadProgress { done(Result.success(it)) } }
            if (saved.stage == Stage.FIXING) break
            Thread.sleep(100)
        }
        assertEquals(Stage.FIXING, saved.stage)
        assertEquals(fix, saved.fix)
    }

    @Test
    fun generateAiPassesServerFailureThrough() {
        val session = CaptureSession(SampleSpec.prototype).apply { skipTo("각") }
        val queue = queue()
        session.writeGak(queue)
        assertThrows<java.io.IOException> {
            await<GeneratedFont> { queue.generateAi("테스트", { throw java.io.IOException("offline") }, it) }
        }
    }

    /** `DMF1`, 한 변 16, 변환(x0 y0 sx sy), 글자 수 1, 코드 포인트와 가운데 8×8이 검은 이미지. little-endian. */
    private fun aiResponse(ch: Char): ByteArray {
        val size = 16
        val buffer = java.nio.ByteBuffer.allocate(4 + 2 + 16 + 4 + 4 + size * size).order(java.nio.ByteOrder.LITTLE_ENDIAN)
        buffer.put("DMF1".toByteArray()).putShort(size.toShort())
        buffer.putFloat(0f).putFloat(880f).putFloat(60f).putFloat(60f)
        buffer.putInt(1).putInt(ch.code)
        for (y in 0 until size) for (x in 0 until size) buffer.put(if (x in 4..11 && y in 4..11) 0 else -1)
        return buffer.array()
    }

    @Test
    fun generateWithoutWritingIsNothingToGenerate() {
        val queue = queue()
        assertThrows<BridgeException.NothingToGenerate> { await<GeneratedFont> { queue.generate("테스트", it) } }
    }

    @Test
    fun generateFailsWhenStoreCannotOpen() {
        val queue = queue(openStore = { throw BridgeException.Store("locked") })
        assertThrows<SaveQueueException.StoreUnavailable> { await<GeneratedFont> { queue.generate("테스트", it) } }
    }

    /** 다시 연 세션이 이전 획과 순서 번호를 겹치지 않고, 첫 미완료 표본에서 이어진다. 복원한 획의 역할은 고정이다. */
    @Test
    fun restoredSessionContinuesWithoutOrderCollision() {
        val queue = queue()
        val first = CaptureSession(SampleSpec.prototype)
        first.writeTo(queue, 120 to 220, 250 to 380) // 가 ㄱ
        first.writeTo(queue, 360 to 210, 360 to 420) // 가 ㅏ
        first.nextSample()
        first.writeTo(queue, 150 to 220, 400 to 220) // 고 ㄱ

        val second = CaptureSession(SampleSpec.prototype)
        second.restore(await { queue.loadResumeState(it) })
        assertEquals("고", second.currentSample.character)
        assertEquals(listOf(Role.L), second.currentRoles)
        second.writeTo(queue, 250 to 300, 250 to 420) // 고 ㅗ

        val strokes = active(queue)
        assertEquals("순서 번호가 이어진다", listOf(0u, 1u), strokes.filter { it.syllable == 0xACE0u }.map { it.order })
        assertEquals(strokes.size, strokes.map { it.strokeId }.toSet().size)
    }

    /** 원본 첨부 실패가 성공한 커밋에 가려지지 않고, 다시 시도하면 첨부된다. */
    @Test
    fun originalAttachFailureIsKeptAndRetried() {
        val queue = queue()
        settledStatus(queue)
        val files = File(root, "files")
        files.setWritable(false)
        try {
            val session = CaptureSession(SampleSpec.prototype)
            session.writeTo(queue, 120 to 220, 250 to 380)
            session.writeTo(queue, 130 to 230, 260 to 390)
            val status = settledStatus(queue)
            assertNotNull(status?.lastError)
            assertEquals("첨부 재시도만 남는다", 2, status?.pending)
            assertFalse("첨부 대기는 입력을 막지 않는다", status!!.backlogged)
            assertEquals("첨부 실패가 이후 획 커밋을 막지 않는다", 2uL, status?.revision)
            val saved = sample(queue, "sample-AC00")
            assertEquals(2, saved.size)
            assertTrue(saved.all { it.nativeOriginal == null })
        } finally {
            files.setWritable(true)
        }
        queue.flush()
        val status = settledStatus(queue)
        assertNull(status?.lastError)
        assertEquals(0, status?.pending)
        assertTrue(sample(queue, "sample-AC00").all { it.nativeOriginal != null })
    }

    /** 공통 계약 호환: Kotlin에서 만든 획(필압·각도 없음 포함)이 Rust 저장소 JSON을 거쳐 필드 그대로 돌아온다. */
    @Test
    fun kotlinStrokeRoundTripsThroughStore() {
        val queue = queue()
        val context = CaptureSession(SampleSpec.prototype).beginStroke(cell, 6.0)
        val bare = listOf(InputPoint(110f, 210f, 0, null, null, null), InputPoint(300.5f, 420.25f, 7, null, null, null))
        val strokes = listOf(
            StrokeConverter.convert(bare, context, "sample-AC00-a", 0u),
            StrokeConverter.convert(points(120 to 220, 250 to 380, pressure = 0.25f), context, "sample-AC00-b", 1u),
        )
        strokes.forEach { queue.enqueue(Command.CommitStroke(it)) }
        assertEquals(strokes, active(queue))
    }

    /** 원본 직렬화가 실패해도 공통 획 커밋은 유지된다. */
    @Test
    fun originalEncodeFailureDoesNotBlockCommit() {
        val queue = queue()
        queue.enqueue(Command.CommitStroke(CaptureSession(SampleSpec.prototype).write(1 to 1))) { error("encode") }
        val status = settledStatus(queue)
        assertEquals(1uL, status?.revision)
        assertEquals(0, status?.pending)
    }

    /** 커밋되지 않은 명령이 남아 있으면 읽기는 실패한다. 빠진 획으로 화면을 그리지 않게 한다. */
    @Test
    fun readFailsWhilePendingCommands() {
        val queue = queue()
        queue.enqueue(Command.UndoStroke("missing"))
        assertEquals(1, assertThrows<SaveQueueException.PendingCommands> { sample(queue, "sample-AC00") }.count)
        assertEquals(1, settledStatus(queue)?.pending)
    }

    /** 연 뒤 초기화에 실패하면 저장소를 닫는다. 배타 잠금이 남지 않아 다음 시도가 바로 성공한다. */
    @Test
    fun storeClosedWhenInitFailsAfterOpen() {
        var attempts = 0
        val queue = queue(openStore = { path ->
            attempts += 1
            val real = StoreHandle.open(path)
            if (attempts > 1) {
                real
            } else {
                // 연 뒤 초기화가 실패하는 저장소. 닫기는 실제 저장소로 넘긴다.
                object : StoreHandle(NoHandle) {
                    override fun createProjectIfMissing(projectId: String, name: String) = throw BridgeException.Store("init")
                    override fun close() = real.close()
                }
            }
        })
        assertNotNull(settledStatus(queue)?.lastError)
        CaptureSession(SampleSpec.prototype).writeTo(queue, 120 to 220, 250 to 380)
        val status = settledStatus(queue)
        assertNull("잠금이 풀려 두 번째 열기가 성공한다", status?.lastError)
        assertEquals(1uL, status?.revision)
    }

    /** 저장소 열기에 실패해도 다음 시도에서 다시 열고 대기 작업을 저장한다. */
    @Test
    fun storeOpenIsRetried() {
        var attempts = 0
        val queue = queue(openStore = { path ->
            attempts += 1
            if (attempts == 1) throw BridgeException.Store("locked")
            StoreHandle.open(path)
        })
        assertNotNull(settledStatus(queue)?.lastError)
        CaptureSession(SampleSpec.prototype).writeTo(queue, 120 to 220, 250 to 380)
        val status = settledStatus(queue)
        assertNull(status?.lastError)
        assertEquals(1uL, status?.revision)
        assertEquals(2, attempts)
    }

    /** 한도를 넘겨도 획은 버리지 않고, 저장소가 돌아오면 `enqueue`·`flush` 없이 스스로 비워 막힘이 풀린다. */
    @Test
    fun backlogBlocksThenDrainsByItself() {
        val failing = AtomicBoolean(true)
        val queue = queue(openStore = { path ->
            if (failing.get()) throw BridgeException.Store("full")
            StoreHandle.open(path)
        }, retryMillis = 50)
        val session = CaptureSession(SampleSpec.prototype)
        val count = SaveQueue.MAX_PENDING_COMMANDS + 1
        // 리비전은 명령마다 오르므로 획 저장 명령만 넣어 획 수와 맞춘다.
        repeat(count - 1) { queue.enqueue(Command.CommitStroke(session.write(120 to 220 + it, 250 to 380))) }
        assertTrue(settledStatus(queue)!!.backlogged)
        queue.enqueue(Command.CommitStroke(session.write(130 to 230, 260 to 390)))
        var status = settledStatus(queue)
        assertEquals("한도를 넘긴 획도 받는다", count, status?.pending)
        assertEquals(0uL, status?.revision)

        failing.set(false)
        val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
        do {
            Thread.sleep(50)
            status = settledStatus(queue)
        } while (status?.pending != 0 && System.nanoTime() < deadline)
        assertFalse(status!!.backlogged)
        assertNull(status.lastError)
        assertEquals(count.toULong(), status.revision)
        assertEquals((0 until count).map { it.toUInt() }, active(queue).map { it.order })
    }
}
