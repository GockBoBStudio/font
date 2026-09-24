package app.songeulkkol.capture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import uniffi.ink_contract.Command
import uniffi.ink_contract.Role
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
        assertEquals(119, samples.size)
        assertEquals(119, samples.map { it.sampleId }.toSet().size)
        assertEquals("가", samples[0].character)
        assertEquals(
            listOf("A", "B", "C", "D", "E·보완", "F·보완", "G·보완"),
            samples.map { it.groupLabel }.distinct(),
        )
    }

    @Test
    fun experimentListAppendsRustExperimentGroup() {
        val samples = SampleSpec.experiment
        assertEquals(SampleSpec.standard, samples.take(119))
        assertEquals(samples.size, samples.map { it.sampleId }.toSet().size)
        val extra = samples.drop(119)
        assertTrue(extra.isNotEmpty())
        assertTrue(extra.all { it.groupLabel == experimentGroup().label })
        assertEquals(setOf("ㄱ", "ㄴ", "ㅅ", "ㅎ"), extra.map { it.jamo.getValue(Role.L) }.toSet())
    }

    @Test
    fun roleIsFixedAtPenDownAndSwitchBlockedWhileWriting() {
        val session = CaptureSession(SampleSpec.prototype)
        val context = session.beginStroke(cell, 6.0)
        assertThrows<CaptureSessionException.StrokeInProgress> { session.nextRole(force = true) }
        assertThrows<CaptureSessionException.StrokeInProgress> { session.undoLast() }
        assertEquals(Role.L, context.role)
        session.endStroke()
        session.commit(context) { id, order -> StrokeConverter.convert(points(1 to 1), context, id, order) }
        session.nextRole()
        assertEquals(Role.V, session.currentRole)
    }

    @Test
    fun emptyRoleNeedsConfirmationAndCancelledStrokeIsDropped() {
        val session = CaptureSession(SampleSpec.prototype)
        session.beginStroke(cell, 6.0)
        session.endStroke() // 취소: 확정 콜백이 오지 않음
        assertEquals(Role.L, assertThrows<CaptureSessionException.RoleEmpty> { session.nextRole() }.role)
        session.nextRole(force = true)
        assertThrows<CaptureSessionException.NoMoreRoles> { session.nextRole(force = true) }
        assertEquals(Role.L, assertThrows<CaptureSessionException.RoleEmpty> { session.nextSample() }.role)
        session.nextSample(force = true)
        assertEquals("고", session.currentSample.character)
        assertEquals(Role.L, session.currentRole)
    }

    @Test
    fun undoTargetsLastStrokeOfCurrentRoleOnly() {
        val session = CaptureSession(SampleSpec.prototype)
        val ids = mutableListOf<String>()
        ids += session.write(1 to 1).strokeId
        session.nextRole()
        ids += session.write(1 to 1).strokeId
        ids += session.write(1 to 1).strokeId
        assertEquals(Command.UndoStroke(ids[2]), session.undoLast())
        assertEquals(Command.UndoStroke(ids[1]), session.undoLast())
        assertNull("다른 역할(L) 획은 되돌리지 않음", session.undoLast())
        assertEquals(listOf(ids[0]), session.strokeIds(Role.L))
    }

    @Test
    fun rewriteClearsOnlyCurrentRole() {
        val session = CaptureSession(SampleSpec.prototype)
        val l = session.write(1 to 1).strokeId
        session.nextRole()
        val v = listOf(session.write(1 to 1).strokeId, session.write(2 to 2).strokeId)
        val (command, removed) = session.rewriteRole()
        assertEquals(Command.RewriteRole("sample-AC00", Role.V), command)
        assertEquals(v, removed)
        assertEquals(listOf(l), session.strokeIds(Role.L))
    }

    @Test
    fun roleGuideStaysInsideCell() {
        for (s in SampleSpec.prototype) {
            for (r in s.roles) {
                val g = RoleGuide.region(r, s.layout)
                assertTrue("${s.character} $r", g.left >= 0 && g.top >= 0 && g.left + g.width <= 1 && g.top + g.height <= 1 + 1e-12)
            }
        }
    }
}

inline fun <reified T : Throwable> assertThrows(crossinline block: () -> Unit): T =
    org.junit.Assert.assertThrows(T::class.java) { block() }
