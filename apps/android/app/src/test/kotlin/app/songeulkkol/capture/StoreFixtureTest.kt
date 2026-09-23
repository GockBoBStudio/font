package app.songeulkkol.capture

import java.io.File
import java.nio.file.Files
import java.security.MessageDigest
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Test
import uniffi.mobile_bridge.StoreHandle

/**
 * 교차 플랫폼 기준 저장소(`fixtures/store/`, Rust `make_store_fixture` 예제가 생성). Rust·iOS 테스트와 같은 파일을 열어
 * 같은 기대값(`expected.json`)과 비교한다.
 */
class StoreFixtureTest {
    private val fixtures = File(System.getProperty("fixtures.dir")!!, "store")
    private val expected: JsonObject = JsonParser.parseString(File(fixtures, "expected.json").readText()).asJsonObject
    private val root: File = Files.createTempDirectory("store-fixture").toFile()
    // 잠금·생성 결과로 기준 파일이 바뀌지 않게 복사본을 연다.
    private val store = File(fixtures, "project").copyRecursively(root).let { StoreHandle.open(root.path) }

    @After
    fun tearDown() {
        store.close()
        root.deleteRecursively()
    }

    @Test
    fun opensWithExpectedState() {
        val resume = store.resumeState(PROJECT_ID)
        assertEquals(expected["revision"].asLong, store.revision(PROJECT_ID).toLong())
        assertEquals(expected["active_stroke_ids"].asJsonArray.map { it.asString }, resume.active.map { it.strokeId })
        assertEquals(
            expected["next_order"].asJsonObject.entrySet().associate { (k, v) -> k to v.asInt },
            resume.nextOrder.associate { it.sampleId to it.next.toInt() },
        )

        val sample = store.sampleStrokes(PROJECT_ID, SAMPLE_ID)
        val rows = expected["sample_strokes"].asJsonArray.map { it.asJsonObject }
        assertEquals(rows.map { it["stroke_id"].asString }, sample.map { it.stroke.strokeId })
        assertEquals(rows.map { it["input_source"].asString }, sample.map { it.stroke.inputSource.name.lowercase() })
        assertEquals(rows.map { it["native_original"].takeUnless { v -> v.isJsonNull }?.asString }, sample.map { it.nativeOriginal?.decodeToString() })

        val generated = store.generate(PROJECT_ID, "기준")
        assertEquals(expected["mapped"].asString, generated.report.mapped)
        assertEquals(expected["missing_slot_count"].asInt, generated.report.missingSlotCount.toInt())
        assertEquals(expected["ttf_sha256"].asString, sha256(generated.ttf))
    }

    /** 다른 플랫폼 원본은 Ink 디코더에 넘기지 않고 공통 획으로 복원한다. */
    @Test
    fun onlyInkOriginalsGoToDecoder() {
        val originals = store.sampleStrokes(PROJECT_ID, SAMPLE_ID).map { InkStrokes.nativeOriginal(it)?.decodeToString() }
        assertEquals(listOf("android-ink-original", null, null), originals)
    }

    private fun sha256(data: ByteArray) = MessageDigest.getInstance("SHA-256").digest(data).joinToString("") { "%02x".format(it) }

    private companion object {
        const val PROJECT_ID = "fixture-project"
        const val SAMPLE_ID = "sample-AC00"
    }
}
