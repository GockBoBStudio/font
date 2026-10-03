package app.songeulkkol

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class GenerationGateTest {
    private val delivered = mutableListOf<String>()
    private var cancels = 0
    private val gate = GenerationGate<String>({ delivered += it }, { cancels++ })

    @Test
    fun `결과가 보상보다 먼저 오면 보상 때 넘긴다`() {
        gate.onResult("a")
        assertEquals(emptyList<String>(), delivered)
        gate.onEarned()
        assertEquals(listOf("a"), delivered)
        gate.onAdClosed()
        assertEquals(0, cancels)
    }

    @Test
    fun `보상이 결과보다 먼저 오면 결과 때 넘긴다`() {
        gate.onEarned()
        gate.onAdClosed()
        assertEquals(emptyList<String>(), delivered)
        gate.onResult("a")
        assertEquals(listOf("a"), delivered)
        assertEquals(0, cancels)
    }

    @Test
    fun `보상 없이 광고를 닫으면 취소하고 이미 온 결과도 버린다`() {
        gate.onResult("a")
        gate.onAdClosed()
        assertTrue(gate.isCancelled)
        assertEquals(1, cancels)
        gate.onEarned()
        assertEquals(emptyList<String>(), delivered)
    }

    @Test
    fun `취소 뒤 늦게 온 결과는 넘기지 않는다`() {
        gate.onAdClosed()
        gate.onResult("a")
        assertEquals(emptyList<String>(), delivered)
        assertEquals(1, cancels)
    }

    @Test
    fun `취소는 한 번만 부른다`() {
        gate.onAdClosed()
        gate.onAdClosed()
        gate.onDestroy()
        assertEquals(1, cancels)
    }

    @Test
    fun `이미 넘긴 뒤 화면이 사라져도 취소하지 않는다`() {
        gate.onEarned()
        gate.onResult("a")
        gate.onDestroy()
        assertFalse(gate.isCancelled)
        assertEquals(0, cancels)
        assertEquals(listOf("a"), delivered)
    }

    @Test
    fun `보상 전에 화면이 사라지면 취소한다`() {
        gate.onResult("a")
        gate.onDestroy()
        assertTrue(gate.isCancelled)
        assertEquals(emptyList<String>(), delivered)
    }

    @Test
    fun `결과는 한 번만 넘긴다`() {
        gate.onEarned()
        gate.onResult("a")
        gate.onResult("b")
        gate.onEarned()
        assertEquals(listOf("a"), delivered)
    }
}
