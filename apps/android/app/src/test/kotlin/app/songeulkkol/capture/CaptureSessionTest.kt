package app.songeulkkol.capture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import uniffi.ink_contract.Command
import uniffi.ink_contract.Role
import uniffi.ink_contract.RoleAssignment
import uniffi.mobile_bridge.experimentGroup

class CaptureSessionTest {
    @Test
    fun prototypeCoversSixLayoutsAndRoles() {
        val samples = SampleSpec.prototype
        assertEquals("가고과각국곽값", samples.joinToString("") { it.character })
        assertEquals(6, samples.map { it.layout }.toSet().size)
        assertEquals(listOf(Role.L, Role.V), samples[0].roles)
        assertEquals(listOf(Role.L, Role.V, Role.T), samples[3].roles)
        assertEquals("ㅄ", samples[6].jamo[Role.T])
        assertEquals("ㅘ", samples[2].jamo[Role.V])
        // iOS와 같은 표본 ID여야 두 플랫폼이 같은 저장소 파일을 이어 쓸 수 있다.
        assertEquals("sample-AC00", samples[0].sampleId)
    }

    @Test
    fun standardListFollowsRustSampleGroups() {
        val samples = SampleSpec.standard
        assertEquals(236, samples.size)
        assertEquals(236, samples.map { it.sampleId }.toSet().size)
        assertEquals("가", samples[0].character)
        // 초성 모음 묶음 6개 × 받침 유무 12칸(A–L) 뒤에 세로 배치 받침 보완(M).
        assertEquals(
            listOf("A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M·보완"),
            samples.map { it.groupLabel }.distinct(),
        )
    }

    @Test
    fun experimentListAppendsRustExperimentGroup() {
        val samples = SampleSpec.experiment
        assertEquals(SampleSpec.standard, samples.take(236))
        assertEquals(samples.size, samples.map { it.sampleId }.toSet().size)
        val extra = samples.drop(236)
        assertTrue(extra.isNotEmpty())
        assertTrue(extra.all { it.groupLabel == experimentGroup().label })
        // 초성 6그룹 비교용 초성 ㄱ·ㅅ과 종성 갈래 비교용 ㄱ(추가 음절 23자).
        assertEquals(setOf("ㄱ", "ㅅ"), extra.map { it.jamo.getValue(Role.L) }.toSet())
        assertEquals(23, extra.size)
    }

    @Test
    fun editsBlockedWhileWriting() {
        val session = CaptureSession(SampleSpec.prototype)
        session.write(*ga[0])
        session.beginStroke(cell, 6.0)
        assertThrows<CaptureSessionException.StrokeInProgress> { session.undoLast() }
        assertThrows<CaptureSessionException.StrokeInProgress> { session.rewriteSample() }
        assertThrows<CaptureSessionException.StrokeInProgress> { session.setBoundaries(1, 1) }
        assertThrows<CaptureSessionException.StrokeInProgress> { session.completeSample() }
        assertThrows<CaptureSessionException.StrokeInProgress> { session.nextSample(force = true) }
        session.endStroke() // 취소: 확정 콜백이 오지 않음
        assertEquals(1, session.currentStrokeIds.size)
    }

    @Test
    fun strokesWrittenInOneGoAreSplitAsTheyCome() {
        val session = CaptureSession(SampleSpec.prototype)
        val committed = ga.map { session.commitStroke(*it) }
        assertEquals(listOf(Role.L, Role.V, Role.V), committed.map { it.commit.stroke.role })
        assertTrue("쓰는 중 앞 획 역할이 바뀌지 않음", committed.all { it.reassign == null })
        assertEquals(listOf(Role.L, Role.V, Role.V), session.currentRoles)
        assertEquals(committed.map { it.commit.stroke.strokeId }, session.currentStrokeIds)
        assertNull("모든 역할에 획이 있어 마칠 때 바뀌지 않음", session.completeSample())
    }

    @Test
    fun laterStrokesCanReassignEarlierOnes() {
        val session = CaptureSession(listOf(SampleSpec.of('간')!!))
        val committed = gan.map { session.commitStroke(*it) }
        assertEquals(listOf(Role.L, Role.V, Role.V, Role.V), committed.map { it.commit.stroke.role })
        assertEquals(listOf(null, null, null), committed.take(3).map { it.reassign })
        val second = committed[1].commit.stroke.strokeId
        assertEquals(Command.AssignRoles("sample-AC04", listOf(RoleAssignment(second, Role.L))), committed[3].reassign)
        assertEquals(listOf(Role.L, Role.L, Role.V, Role.V), session.currentRoles)
        assertEquals(listOfNotNull(committed[3].commit, committed[3].reassign), committed[3].commands)
    }

    @Test
    fun completingFillsEmptyRolesAndAsksOnce() {
        val session = CaptureSession(listOf(SampleSpec.of('간')!!, SampleSpec.of('가')!!))
        gan.forEach { session.write(*it) }
        assertFalse("쓰는 중에는 여백을 보지 않는다", session.needsCheck)
        val review = session.completeSample()
        assertNotNull("받침이 비어 다시 나누고 확인을 요청한다", review?.reassign)
        assertEquals(Role.T, session.currentRoles.last())
        assertNull("같은 획으로 다시 마치면 넘어간다", session.completeSample())
        session.nextSample()
        assertEquals("가", session.currentSample.character)
    }

    @Test
    fun previousSampleKeepsWrittenStrokes() {
        val session = CaptureSession(listOf(SampleSpec.of('간')!!, SampleSpec.of('가')!!))
        assertThrows<CaptureSessionException.NoMoreSamples> { session.previousSample() }
        gan.forEach { session.write(*it) }
        session.completeSample()
        val roles = session.currentRoles
        session.nextSample()
        session.previousSample()
        assertEquals("간", session.currentSample.character)
        assertEquals(roles, session.currentRoles)
        assertTrue("돌아온 글자도 되돌릴 수 있다", session.undoLast().isNotEmpty())
    }

    @Test
    fun ambiguousSplitAsksOnceWithoutReassigning() {
        val session = CaptureSession(SampleSpec.prototype)
        // 둘째 세로획이 초성 구역 안(x 0.5)이지만 중성 구역과 0.11 떨어져, 획수 비용과 거의 비긴다(여백 0.013).
        session.write(*ga[0])
        session.write(at(0.5, 0.1), at(0.5, 0.9))
        session.write(at(0.75, 0.05), at(0.75, 0.95))
        assertEquals(listOf(Role.L, Role.L, Role.V), session.currentRoles)
        assertFalse(session.needsCheck)
        assertEquals(Review(null), session.completeSample())
        assertTrue(session.needsCheck)
        assertNull("한 번 더 누르면 넘어간다", session.completeSample())
        // 획이 바뀌면 다시 확인한다.
        session.undoLast()
        session.write(at(0.75, 0.05), at(0.75, 0.95))
        assertEquals(Review(null), session.completeSample())
    }

    @Test
    fun grabOnlyNearHandles() {
        // 받침 있는 4획, 경계 1·3. 반 칸 안에서만 잡는다.
        assertEquals(1, grabHandle(1.2, 0.5, 1, 3, hasFinal = true))
        assertEquals(2, grabHandle(2.6, 0.5, 1, 3, hasFinal = true))
        assertEquals("칸 가운데는 어느 손잡이에서도 멀다", 0, grabHandle(0.4, 0.3, 1, 3, hasFinal = true))
        assertEquals("받침 없는 음절은 앞 손잡이뿐", 1, grabHandle(3.8, 3.0, 1, 4, hasFinal = false))
        assertEquals("끝에서 겹치면 앞 손잡이", 1, grabHandle(4.0, 0.5, 4, 4, hasFinal = true))
    }

    @Test
    fun rolesOutOfOrderAreDetected() {
        assertTrue(inOrder(listOf(Role.L, Role.L, Role.V, Role.T)))
        assertTrue(inOrder(emptyList()))
        assertFalse(inOrder(listOf(Role.L, Role.V, Role.L)))
    }

    @Test
    fun restoredRolesWithoutValidBoundariesDoNotFitBar() {
        assertTrue(fitsBar(emptyList(), hasFinal = true))
        assertTrue(fitsBar(listOf(Role.L), hasFinal = true))
        assertTrue(fitsBar(listOf(Role.L, Role.V, Role.T), hasFinal = true))
        assertFalse("순서 섞임", fitsBar(listOf(Role.V, Role.L), hasFinal = true))
        assertFalse("중성 없이 종성", fitsBar(listOf(Role.L, Role.T), hasFinal = true))
        assertFalse("초성 없음", fitsBar(listOf(Role.V), hasFinal = false))
    }

    @Test
    fun dragKeepsBoundariesValid() {
        for (n in 1..4) {
            for (hasFinal in listOf(true, false)) {
                for (first in 0..n) for (second in 0..n) {
                    if (!validBoundaries(first, second, n, hasFinal)) continue
                    for (handle in if (hasFinal) listOf(1, 2) else listOf(1)) for (at in -1..n + 1) {
                        val (f, s) = dragBoundary(handle, at, first, second, n)
                        assertTrue("$n $hasFinal ($first,$second) $handle→$at", validBoundaries(f, s, n, hasFinal))
                    }
                }
            }
        }
        assertEquals("앞 손잡이는 뒤 손잡이를 넘지 않는다", 1 to 2, dragBoundary(1, 3, 1, 2, 3))
        assertEquals("끝에서는 겹칠 수 있다", 3 to 3, dragBoundary(1, 3, 1, 3, 3))
        assertEquals("중성은 비울 수 없다", 1 to 2, dragBoundary(2, 1, 1, 3, 3))
    }

    @Test
    fun boundaryBarPinsRolesAndLaterStrokesFollow() {
        val session = CaptureSession(SampleSpec.prototype)
        val ids = ga.map { session.write(*it).strokeId }
        assertThrows<IllegalArgumentException> { session.setBoundaries(0, 3) }
        assertThrows<IllegalArgumentException> { session.setBoundaries(1, 2) } // 받침 없는 음절: 두 번째 손잡이는 끝
        assertEquals(Command.AssignRoles("sample-AC00", listOf(RoleAssignment(ids[1], Role.L))), session.setBoundaries(2, 3))
        assertNull("바뀐 획이 없음", session.setBoundaries(2, 3))
        assertFalse(session.needsCheck)
        // 고정한 앞 획은 그대로 두고 새 획만 나눈다.
        session.write(at(0.8, 0.3), at(0.9, 0.3))
        assertEquals(listOf(Role.L, Role.L, Role.V, Role.V), session.currentRoles)
    }

    @Test
    fun validBoundariesAllowOnlyTrailingEmptyRoles() {
        assertTrue(validBoundaries(1, 1, 1, hasFinal = true)) // 초성만 씀
        assertTrue(validBoundaries(1, 2, 2, hasFinal = true)) // 종성 아직
        assertTrue(validBoundaries(1, 2, 3, hasFinal = true))
        assertFalse(validBoundaries(1, 1, 3, hasFinal = true)) // 중성 없이 종성
        assertFalse(validBoundaries(0, 1, 3, hasFinal = true))
        assertFalse(validBoundaries(1, 2, 3, hasFinal = false))
        assertTrue(validBoundaries(3, 3, 3, hasFinal = false))
    }

    @Test
    fun undoRemovesLastStrokeAndResplits() {
        val session = CaptureSession(SampleSpec.prototype)
        val ids = ga.map { session.write(*it).strokeId }
        assertEquals(listOf<Command>(Command.UndoStroke(ids[2])), session.undoLast())
        assertEquals(listOf(Role.L, Role.V), session.currentRoles)
        session.undoLast()
        session.undoLast()
        assertTrue(session.undoLast().isEmpty())
    }

    @Test
    fun rewriteClearsWholeSample() {
        val session = CaptureSession(SampleSpec.prototype)
        val ids = ga.map { session.write(*it).strokeId }
        val (commands, removed) = session.rewriteSample()
        assertEquals(listOf(Command.RewriteRole("sample-AC00", Role.L), Command.RewriteRole("sample-AC00", Role.V)), commands)
        assertEquals(ids, removed)
        assertTrue(session.currentStrokeIds.isEmpty())
        assertTrue("빈 표본은 명령 없음", session.rewriteSample().first.isEmpty())
    }

    @Test
    fun incompleteSampleNeedsConfirmation() {
        val session = CaptureSession(SampleSpec.prototype)
        session.write(*ga[0])
        assertNull("한 획으로는 모든 역할을 채울 수 없음", session.completeSample())
        assertEquals(Role.V, assertThrows<CaptureSessionException.RoleEmpty> { session.nextSample() }.role)
        session.nextSample(force = true)
        assertEquals("고", session.currentSample.character)
        assertTrue(session.currentRoles.isEmpty())
    }

    @Test
    fun everyListedSyllableHasGhost() {
        // 실험 목록은 표준 목록 전체를 포함한다. 모두 안내 글자와 구역 표가 있어야 자동으로 나눌 수 있다.
        for (s in SampleSpec.experiment) assertTrue(s.character, RoleGuide.hasGhost(s))
        assertFalse(RoleGuide.hasGhost(SampleSpec.of('뷁')!!))
    }
}

inline fun <reified T : Throwable> assertThrows(crossinline block: () -> Unit): T =
    org.junit.Assert.assertThrows(T::class.java) { block() }
