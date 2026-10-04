package app.songeulkkol.capture

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PendingStrokesTest {
    private val context = CaptureSession(SampleSpec.prototype).beginStroke(cell, 6.0)
    private val point = points(1 to 2).single()

    /** 먼저 저장한 획의 (키, 점 수)를 기록하고 획 ID를 돌려준다. */
    private fun PendingStrokes<Int>.commitLifted(): List<Pair<Int, Int>> {
        val committed = mutableListOf<Pair<Int, Int>>()
        commitLifted { ctx, pts ->
            assertEquals(context, ctx)
            committed += committed.size to pts.size
            "id-${committed.size - 1}"
        }
        return committed
    }

    @Test
    fun inkFirstCommitsOnce() {
        val pending = PendingStrokes<Int>().apply { begin(1, context); append(1, point); lift(1) }
        assertTrue(pending.takeForInk(1) is PendingStrokes.Finished.Commit)
        assertTrue(pending.isEmpty)
        assertTrue(pending.commitLifted().isEmpty())
        assertNull(pending.takeForInk(1))
    }

    @Test
    fun inkAfterFallbackOnlyDraws() {
        val pending = PendingStrokes<Int>().apply { begin(1, context); append(1, point); append(1, point); lift(1) }
        assertEquals(listOf(0 to 2), pending.commitLifted())
        // 다시 불러도 두 번 저장하지 않는다.
        assertTrue(pending.commitLifted().isEmpty())
        val finished = pending.takeForInk(1) as PendingStrokes.Finished.DrawOnly
        assertEquals("id-0", finished.strokeId)
        assertTrue(pending.isEmpty)
    }

    @Test
    fun fallbackSkipsStrokeStillDownAndKeepsPenDownOrder() {
        val pending = PendingStrokes<Int>().apply {
            begin(7, context); append(7, point); lift(7)
            begin(3, context); append(3, point); append(3, point); lift(3)
            begin(5, context); append(5, point) // 펜이 닿아 있다
        }
        assertEquals(listOf(0 to 1, 1 to 2), pending.commitLifted())
        assertTrue(pending.takeForInk(5) is PendingStrokes.Finished.Commit)
    }

    @Test
    fun pointsAfterLiftAreIgnored() {
        val pending = PendingStrokes<Int>().apply { begin(1, context); append(1, point); lift(1); append(1, point) }
        assertEquals(listOf(0 to 1), pending.commitLifted())
    }

    @Test
    fun cancelledStrokeIsNeverCommitted() {
        val pending = PendingStrokes<Int>().apply { begin(1, context); append(1, point); lift(1); cancel(1) }
        assertTrue(pending.isEmpty)
        assertTrue(pending.commitLifted().isEmpty())
        assertNull(pending.takeForInk(1))
    }

    @Test
    fun droppingLiftedUnconfirmedStrokesFreesThePendingList() {
        val pending = PendingStrokes<Int>().apply {
            begin(1, context); append(1, point); lift(1)
            begin(2, context); append(2, point) // 펜이 닿아 있는 획은 건드리지 않는다.
        }
        assertEquals(listOf(0 to 1), pending.commitLifted())
        assertEquals(listOf(1), pending.dropLifted())
        assertTrue(!pending.isEmpty)
        // 버린 획의 뒤늦은 Ink 확정은 모르는 획이라 무시된다(이미 저장했으므로 다시 저장하지 않는다).
        assertNull(pending.takeForInk(1))
        pending.cancel(2)
        assertTrue(pending.isEmpty)
        assertTrue(pending.dropLifted().isEmpty())
    }
}
