package app.songeulkkol.capture

import java.io.File
import java.nio.file.Files
import java.util.concurrent.Executor
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class CaptureProjectTest {
    private val root: File = Files.createTempDirectory("captureproject").toFile()
    private val project = CaptureProject(root, "prototype", "테스트", Executor { it.run() })

    @After
    fun tearDown() {
        runCatching { project.saveQueue.close() }
        root.deleteRecursively()
    }

    @Test
    fun beginFixWithSeveralCharactersMakesOneSamplePerCharacter() {
        val main = project.session
        assertTrue(project.beginFix(listOf('뇨', '봐', '퀴'), "써 주세요", now = 1000))
        assertTrue(project.isFixing)
        assertEquals("뇨봐퀴", project.session.samples.joinToString("") { it.character })
        // 글자마다 다른 새 표본 ID라 이전에 쓴 표본을 덮지 않고 슬롯 원본만 새로 쓴 것으로 바뀐다.
        val ids = project.session.samples.map { it.sampleId }
        assertEquals(3, ids.toSet().size)
        assertTrue(ids.all { it.startsWith("fix-") && it.endsWith("-1000") })
        assertTrue(project.session.writtenSamples.isEmpty())
        project.endFix()
        assertFalse(project.isFixing)
        assertSame(main, project.session)
    }

    @Test
    fun beginFixRejectsNonSyllablesAndKeepsTheSession() {
        val main = project.session
        assertFalse(project.beginFix(listOf('가', 'a'), "써 주세요"))
        assertFalse(project.beginFix(emptyList(), "써 주세요"))
        assertFalse(project.isFixing)
        assertSame(main, project.session)
    }

    @Test
    fun beginFixWithOneCharacterKeepsTheSingleCharacterFlow() {
        assertTrue(project.beginFix('뇨', now = 5))
        assertEquals(1, project.session.samples.size)
        assertEquals("fix-B1E8-5", project.session.currentSample.sampleId)
    }
}
