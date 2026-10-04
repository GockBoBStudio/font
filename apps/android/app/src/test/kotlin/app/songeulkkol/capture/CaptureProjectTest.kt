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

    /** 진행 상태는 두 앱이 같은 한 줄로 저장하고, 못 알아보면 아무것도 하지 않던 상태다. */
    @Test
    fun progressRoundTripsAndFallsBackWhenUnreadable() {
        val p = Progress(Stage.FIXING, adEarned = true, selected = listOf(3, 40), fix = FixPlan("뇨봐", listOf("fix-1", "fix-2"), "다시 쓰기"))
        assertEquals(p, Progress.decode(p.encode()))
        // 모두 해제한 빈 선택도 저장한 것이라 처음 상태와 구분된다.
        assertEquals(Progress(Stage.REVIEW, touched = true), Progress.decode(Progress(Stage.REVIEW, touched = true).encode()))
        assertFalse(Progress.decode(Progress(Stage.REVIEW).encode()).touched)
        assertEquals(Progress(), Progress.decode(null))
        assertEquals(Progress(), Progress.decode("garbage"))
        assertEquals(Progress(Stage.REVIEW, selected = listOf(7)), Progress.decode(Progress(Stage.REVIEW, selected = listOf(7)).encode()))
        // 글자 수와 표본 ID 수가 다르면 다시 쓰기 목록은 버린다.
        assertEquals(null, Progress.decode("v1\tfixing\t0\t\t다시 쓰기\t뇨봐\tfix-1").fix)
    }

    /** 검수에서 시작한 다시 쓰기를 취소하면 그때 고른 조각 그대로 검수로 돌아가고, 다른 곳에서 시작했으면 완성·작성으로 돌아간다. */
    @Test
    fun cancelFixReturnsToWhereItStarted() {
        project.setProgress(Progress(Stage.REVIEW))
        assertTrue(project.beginFix(listOf('뇨'), "다시 쓰기", review = listOf(3, 8), now = 1))
        project.cancelFix(built = true)
        assertEquals(Progress(Stage.REVIEW, selected = listOf(3, 8), touched = true), project.progress)

        // 고른 조각이 없어도 검수에서 시작했으면 검수로 돌아간다.
        assertTrue(project.beginFix(listOf('뇨'), "다시 쓰기", review = emptyList(), now = 2))
        project.cancelFix(built = true)
        assertEquals(Progress(Stage.REVIEW, touched = true), project.progress)

        assertTrue(project.beginFix('뇨', now = 3))
        project.cancelFix(built = true)
        assertEquals(Progress(Stage.DONE), project.progress)
        assertTrue(project.beginFix('뇨', now = 4))
        project.cancelFix(built = false)
        assertEquals(Progress(Stage.WRITING), project.progress)
    }

    /** 다시 쓰기 중에 앱이 종료돼도 같은 글자·표본 ID로 다시 쓰기 세션이 돌아오고, 이미 쓴 획은 이어받는다. */
    @Test
    fun fixSessionSurvivesRestart() {
        assertTrue(project.beginFix(listOf('뇨', '봐'), "다시 쓰기", now = 77))
        val ids = project.session.samples.map { it.sampleId }
        project.saveQueue.flush()
        project.saveQueue.close()

        val again = CaptureProject(root, "prototype", "테스트", Executor { it.run() })
        // 저장 큐가 따로 돌므로 완료를 기다린다.
        val done = java.util.concurrent.CompletableFuture<Boolean>()
        again.restoreIfNeeded { done.complete(it.isSuccess) }
        assertTrue(done.get(10, java.util.concurrent.TimeUnit.SECONDS))
        assertTrue(again.isFixing)
        assertEquals("뇨봐", again.session.samples.joinToString("") { it.character })
        assertEquals(ids, again.session.samples.map { it.sampleId })
        assertEquals(Stage.FIXING, again.progress.stage)
        again.endFix()
        again.setProgress(Progress(Stage.DONE))
        again.saveQueue.close()
    }

    /** 이어 할 단계는 한 번만 나온다(화면이 다시 만들어져도 생성·조합이 또 돌지 않는다). 복원하지 못한 다시 쓰기는 단계를 되돌린다. */
    @Test
    fun resumableIsTakenOnceAndBrokenFixIsReset() {
        project.setProgress(Progress(Stage.FIXING, fix = FixPlan("뇨봐", listOf("only-one"), "다시 쓰기")))
        project.saveQueue.flush()
        project.saveQueue.close()
        val again = CaptureProject(root, "prototype", "테스트", Executor { it.run() })
        val done = java.util.concurrent.CompletableFuture<Boolean>()
        again.restoreIfNeeded { done.complete(it.isSuccess) }
        assertTrue(done.get(10, java.util.concurrent.TimeUnit.SECONDS))
        // 글자 수와 표본 ID 수가 달라 복원하지 못했으므로 단계가 되돌려졌고 이어 할 것이 없다.
        assertFalse(again.isFixing)
        assertEquals(Stage.WRITING, again.progress.stage)
        assertEquals(null, again.takeResumable())
        again.saveQueue.close()
    }
}
