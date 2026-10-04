package app.songeulkkol

import android.content.Context
import app.songeulkkol.capture.GeneratedFont
import java.io.File
import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject

/** 홈 목록의 글씨체 한 개. 획 저장소는 [dir]에, 마지막으로 만든 TTF는 [FontLibrary.ttfFile]에 둔다. */
data class FontEntry(
    val id: String,
    val name: String,
    val createdAt: Long,
    /** `filesDir` 기준 저장소 폴더. */
    val dir: String,
    /** 저장소 안 프로젝트 ID(`CaptureProject.projectId`). */
    val projectId: String,
    /** 지금까지 쓴 참고 글자 수(홈 진행 막대용). */
    val written: Int = 0,
    /** 만든 폰트의 글자 수. 0이면 아직 만들지 않았다. */
    val glyphs: Int = 0,
    /** 마지막으로 폰트를 만든 시각. 0이면 만든 적 없다. */
    val builtAt: Long = 0,
    /** 미리보기 요약([FontLibrary.preview])을 저장했는지. 요약이 생기기 전에 만든 글씨체는 false라 한 번 다시 조합해야 한다. */
    val summarized: Boolean = false,
    val aiSlots: Int = 0,
    val unmapped: List<String> = emptyList(),
    val seconds: Double = 0.0,
    /** 앱이 종료돼도 이어 할 수 있게 저장소에 적은 단계의 사본(`capture.Stage.code`). 홈 카드가 「검수 중」 같은 상태를 보인다. */
    val stage: String = "",
    /** 다시 쓰기 중일 때 글자 수(카드의 「다시 쓰기 N자」용). */
    val fixCount: Int = 0,
) {
    val isDone get() = glyphs > 0
}

/**
 * 글씨체 목록. 글씨체마다 저장소 폴더를 따로 쓰므로(`filesDir/fonts/<id>`) 한 글씨체를 지워도 다른 글씨체에 영향이 없다.
 * 예전 단일 AI 프로젝트(`filesDir/ai`, 프로젝트 ID `ai36`)는 처음 열 때 첫 글씨체로 목록에 올린다(폴더는 옮기지 않는다).
 */
class FontLibrary(private val context: Context) {
    private val prefs = context.getSharedPreferences("fonts", Context.MODE_PRIVATE)
    private val ttfDir get() = File(context.filesDir, "font-ttf")

    fun list(): List<FontEntry> {
        val raw = prefs.getString(KEY, null)
        if (raw == null) return migrate()
        return parse(raw)
    }

    operator fun get(id: String): FontEntry? = list().firstOrNull { it.id == id }

    fun add(name: String): FontEntry {
        val id = UUID.randomUUID().toString().take(8)
        val entry = FontEntry(id, name, System.currentTimeMillis(), "fonts/$id", id)
        save(list() + entry)
        return entry
    }

    fun update(id: String, change: (FontEntry) -> FontEntry) = save(list().map { if (it.id == id) change(it) else it })

    /** 목록에서 지우고 저장소·TTF를 삭제한다. 호출한 쪽이 먼저 그 프로젝트의 저장 큐를 닫아야 한다. */
    fun delete(id: String) {
        val entry = get(id) ?: return
        save(list().filter { it.id != id })
        File(context.filesDir, entry.dir).deleteRecursively()
        ttfFile(id).delete()
    }

    fun ttfFile(id: String) = File(ttfDir, "$id.ttf")

    /**
     * 만든 폰트와 미리보기 요약을 보관하고 화면에 넘길 요약을 돌려준다(홈 카드가 그 글씨체로 보이고, 열 때 다시 조합하지 않는다).
     * 처음 생성(`firstBuild`)이 아니라 다시 맞춘 결과면 처음 생성에 걸린 시간은 저장해 둔 값을 그대로 쓴다(저장해 둔 값이 없으면 이번 값).
     * 만든 글자가 없으면 보관하지 않는다.
     */
    fun saveBuilt(id: String, font: GeneratedFont, firstBuild: Boolean): PreviewInfo {
        val built = font.toPreview()
        if (built.glyphs == 0) return built
        val seconds = if (firstBuild) built.seconds else get(id)?.takeIf { it.summarized }?.seconds ?: built.seconds
        val info = built.copy(seconds = seconds)
        ttfDir.mkdirs()
        ttfFile(id).writeBytes(info.data)
        update(id) {
            it.copy(glyphs = info.glyphs, builtAt = System.currentTimeMillis(), summarized = true, aiSlots = info.aiSlots, unmapped = info.unmapped, seconds = seconds)
        }
        return info
    }

    /** 저장해 둔 폰트와 요약으로 만든 미리보기 입력. 요약이 없거나 파일을 못 읽으면 null(다시 조합해야 한다). */
    fun preview(id: String): PreviewInfo? {
        val entry = get(id)?.takeIf { it.summarized } ?: return null
        val data = runCatching { ttfFile(id).readBytes() }.getOrNull() ?: return null
        return PreviewInfo(data, entry.builtAt.toULong(), entry.glyphs, null, entry.aiSlots, entry.unmapped, entry.seconds)
    }

    private fun migrate(): List<FontEntry> {
        val legacy = File(context.filesDir, "ai")
        val entries = if (legacy.isDirectory) {
            listOf(FontEntry(LEGACY_ID, "내 글씨체", legacy.lastModified().takeIf { it > 0 } ?: System.currentTimeMillis(), "ai", "ai36"))
        } else {
            emptyList()
        }
        save(entries)
        return entries
    }

    private fun save(entries: List<FontEntry>) {
        val array = JSONArray()
        for (e in entries) {
            array.put(
                JSONObject()
                    .put("id", e.id).put("name", e.name).put("createdAt", e.createdAt).put("dir", e.dir)
                    .put("projectId", e.projectId).put("written", e.written).put("glyphs", e.glyphs).put("builtAt", e.builtAt)
                    .put("summarized", e.summarized).put("aiSlots", e.aiSlots).put("unmapped", JSONArray(e.unmapped)).put("seconds", e.seconds)
                    .put("stage", e.stage).put("fixCount", e.fixCount),
            )
        }
        prefs.edit().putString(KEY, array.toString()).apply()
    }

    private fun parse(raw: String): List<FontEntry> {
        val array = JSONArray(raw)
        return List(array.length()) {
            val o = array.getJSONObject(it)
            FontEntry(
                o.getString("id"), o.getString("name"), o.getLong("createdAt"), o.getString("dir"), o.getString("projectId"),
                o.optInt("written"), o.optInt("glyphs"), o.optLong("builtAt"),
                o.optBoolean("summarized"), o.optInt("aiSlots"),
                o.optJSONArray("unmapped")?.let { u -> List(u.length()) { i -> u.getString(i) } }.orEmpty(), o.optDouble("seconds", 0.0),
                o.optString("stage"), o.optInt("fixCount"),
            )
        }
    }

    companion object {
        /** 글씨체 이름을 파일 이름으로 쓸 때: 경로 구분자·예약 문자·제어 문자를 `_`로 바꾼다. 비면 `font`. */
        fun fileName(name: String): String =
            name.replace(Regex("[\\\\/:*?\"<>|\\p{Cntrl}]"), "_").trim().trim('.').ifEmpty { "font" }

        private const val KEY = "list"
        /** 예전 단일 프로젝트를 올린 항목의 ID. debug 도구(`app.ai`)도 같은 프로젝트를 쓴다. */
        const val LEGACY_ID = "legacy"
        /** 글씨체 이름 최대 길이(시안: 12칸). */
        const val MAX_NAME = 12
    }
}
