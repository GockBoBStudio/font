package app.songeulkkol

import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.FrameLayout
import android.widget.GridLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import app.songeulkkol.capture.Progress
import app.songeulkkol.capture.Stage
import app.songeulkkol.ui.Theme
import app.songeulkkol.ui.Toolbar
import app.songeulkkol.ui.dp
import app.songeulkkol.ui.enabledLook
import app.songeulkkol.ui.isTablet
import app.songeulkkol.ui.label
import app.songeulkkol.ui.outlineButton
import app.songeulkkol.ui.primaryButton
import app.songeulkkol.ui.roundRect
import app.songeulkkol.ui.showPopover
import app.songeulkkol.ui.squareButton
import app.songeulkkol.ui.textButton
import app.songeulkkol.ui.titleBlock
import java.io.File
import uniffi.mobile_bridge.fontChars
import uniffi.mobile_bridge.slotIdsOf

/** 가로 폭에 맞춰 정사각형이 되는 칸. */
private class SquareFrame(context: Context) : FrameLayout(context) {
    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) = super.onMeasure(widthMeasureSpec, widthMeasureSpec)
}

/**
 * AI가 만든 조각을 새로 맞춘 글자를 한눈에 보고 잘못된 조각을 고르는 검수 화면(AI 만들기의 마지막 확인).
 *
 * 글자는 AI가 만든 음절 그대로가 아니라 초·중·종성 조각을 다른 글자의 것과 맞춘 것이라, 조각 분리가 틀리면 어색하게 보인다.
 * 글자를 누르면 큰 글자와 「초·중·종」 칩이 뜬다. 칩은 여럿 고를 수 있고 누르는 즉시 적용된다(바깥을 누르면 닫힐 뿐 선택은 그대로다).
 * 고른 조각은 같은 조각을 가진 다른 글자에서도 그 부분의 획만 칠해져(역할별 폰트를 겹쳐 그린다) 이미 표시한 줄 알 수 있고, 나머지 부분은 따로 본다.
 * 위쪽 도구줄에 「N조각 다시 쓰기」(고른 조각의 출처 글자만 다시 쓰게 한다, `SaveQueue.rewriteSlots`)와
 * 「다음 단계」(지금 폰트로 미리보기·내보내기)가 있다. 다 쓰고 나면 다시 검수하지 않고 곧바로 폰트를 만든다(`CaptureActivity.finishFix`).
 * 만들지 못한 글자는 처음부터 모든 조각을 표시하고 「못 만듦」이라고 적는다. 역할별 폰트가 없으면 글자 전체를 칠한다.
 */
class ReviewActivity : ComponentActivity() {
    private lateinit var font: PreviewInfo
    private lateinit var chars: List<String>
    /** 고른 조각의 슬롯 번호(`slotIdsOf`). 같은 조각이면 글자가 달라도 번호가 같다. */
    private val selected = linkedSetOf<Int>()
    /** 글자마다 초·중·종성 슬롯 번호(없으면 -1). */
    private val slotsOf = mutableMapOf<String, IntArray>()
    /** 초·중·종성 순 역할별 폰트. 읽기 전·없으면 `null`이라 글자 전체로 그린다. */
    private var roleFaces: List<Typeface>? = null
    private lateinit var fullFace: Typeface
    private var openGlyph: Pair<String, List<TextView>>? = null
    private lateinit var rewriteButton: Button
    private lateinit var nextButton: Button
    private lateinit var subView: TextView
    private val cells = mutableMapOf<String, Pair<FrameLayout, List<TextView>>>()
    private val badges = mutableMapOf<String, TextView>()
    private val missing = mutableSetOf<String>()
    private val key by lazy { intent.getStringExtra(SongeulkkolApp.EXTRA_PROJECT) ?: FontLibrary.LEGACY_ID }
    private val reviewDir get() = File(cacheDir, "review")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = application as SongeulkkolApp
        val project = app.project(key)
        // 방금 만든 결과가 메모리에 있으면 그대로 쓰고, 앱이 종료됐다 다시 켜졌으면 저장소에서 스스로 불러온다(고른 조각도 저장돼 있다).
        val cachedFont = app.preview
        val cachedChars = app.reviewChars
        project.restoreIfNeeded { restored ->
            if (restored.isFailure) {
                // 복원에 실패하면 저장된 선택을 못 읽으므로 처음 상태로 열었다가 그 선택을 덮어쓰지 않게 닫는다(홈에서 다시 누르면 다시 시도한다).
                Toast.makeText(this, "검수 화면을 열지 못했어요. 홈에서 다시 눌러 주세요.", Toast.LENGTH_LONG).show()
                return@restoreIfNeeded finish()
            }
            if (cachedFont != null && cachedChars != null) build(savedInstanceState, cachedFont, cachedChars, project)
            else loadSaved(savedInstanceState, app, project)
        }
    }

    /**
     * 앱이 종료됐다 돌아왔을 때 저장소에서 폰트와 검수 글자를 불러온다. 폰트 요약이 없으면(저장에 실패했거나 옛 글씨체) 저장소에서
     * 다시 조합한다. 읽기가 실패하면 검수 단계를 그대로 두고 닫는다(홈 카드를 다시 누르면 다시 시도한다): 실패를 「검수할 글자 없음」으로
     * 읽어 미리보기로 넘기지 않는다.
     */
    private fun loadSaved(savedInstanceState: Bundle?, app: SongeulkkolApp, project: app.songeulkkol.capture.CaptureProject) {
        fun fail() {
            Toast.makeText(this, "검수 화면을 열지 못했어요. 홈에서 다시 눌러 주세요.", Toast.LENGTH_LONG).show()
            finish()
        }
        fun withFont(onReady: (PreviewInfo) -> Unit) {
            app.library.preview(key)?.let { return onReady(it) }
            project.saveQueue.rebuildComposed(app.library[key]?.name ?: "font") { result ->
                if (isDestroyed) return@rebuildComposed
                result.onSuccess { onReady(app.library.saveBuilt(key, it, firstBuild = false)) }.onFailure { fail() }
            }
        }
        withFont { saved ->
            // 저장해 둔 요약에는 만든 글자가 없어서, 만들지 못한 글자를 가려내려고 폰트에서 읽는다. TTF 전체를 검증하므로 메인 스레드 밖에서 한다.
            Thread {
                val inFont = fontChars(saved.data).map { it.toInt() }.toIntArray()
                val info = saved.copy(mapped = String(inFont, 0, inFont.size))
                runOnUiThread { if (!isDestroyed) loadReviewChars(savedInstanceState, app, project, info) }
            }.start()
        }
    }

    private fun loadReviewChars(savedInstanceState: Bundle?, app: SongeulkkolApp, project: app.songeulkkol.capture.CaptureProject, info: PreviewInfo) {
        fun fail() {
            Toast.makeText(this, "검수 화면을 열지 못했어요. 홈에서 다시 눌러 주세요.", Toast.LENGTH_LONG).show()
            finish()
        }
        project.saveQueue.reviewChars { result ->
            if (isDestroyed) return@reviewChars
            val chars = result.getOrNull() ?: return@reviewChars fail()
            if (chars.isEmpty()) {
                // 읽기가 성공했고 검수할 글자가 없을 때만 미리보기로 간다.
                project.setProgress(Progress(Stage.DONE))
                startActivity(
                    Intent(this, PreviewActivity::class.java)
                        .putExtra(PreviewActivity.EXTRA_FAMILY, intent.getStringExtra(PreviewActivity.EXTRA_FAMILY) ?: "font")
                        .putExtra(SongeulkkolApp.EXTRA_PROJECT, key),
                )
                return@reviewChars finish()
            }
            app.preview = info
            app.reviewChars = chars
            build(savedInstanceState, info, chars, project)
        }
    }

    private fun build(savedInstanceState: Bundle?, info: PreviewInfo, text: String, project: app.songeulkkol.capture.CaptureProject) {
        if (isDestroyed) return
        val app = application as SongeulkkolApp
        font = info
        chars = text.codePoints().toArray().map { String(Character.toChars(it)) }
        // 조각을 못 떼 만들지 못한 글자는 시스템 글꼴로 멀쩡히 보이므로 처음부터 표시해 둔다. 수정하기가 그 조각의 출처 글자를 다시 쓰게 한다.
        val mapped = font.mapped
        if (mapped != null) missing.addAll(chars.filter { it !in mapped })
        val ids = slotIdsOf(chars.map { it.codePointAt(0).toUInt() })
        chars.forEachIndexed { i, c -> slotsOf[c] = intArrayOf(ids[3 * i], ids[3 * i + 1], ids[3 * i + 2]) }
        // 고른 조각: 화면이 다시 만들어졌으면 그 값, 앱이 종료됐다 돌아왔으면 저장소 값, 처음이면 만들지 못한 글자의 조각이다.
        val saved = savedInstanceState?.getIntegerArrayList(STATE_SELECTED)
            ?: project.progress.takeIf { it.stage == Stage.REVIEW && it.touched }?.selected
        if (saved != null) selected.addAll(saved) else missing.forEach { selected.addAll(slotsOf.getValue(it).filter { id -> id >= 0 }) }

        val typeface = runCatching {
            reviewDir.deleteRecursively()
            reviewDir.mkdirs()
            Typeface.Builder(File(reviewDir, "review-r${font.revision}.ttf").apply { writeBytes(font.data) }).build()
        }.getOrNull()
        // 만든 폰트를 못 읽으면 시스템 글꼴이 멀쩡한 글자처럼 보여 검수가 무의미해진다. 승인하지 못하게 닫는다.
        if (typeface == null) {
            Toast.makeText(this, "만든 폰트를 읽지 못했어요. 작성 화면에서 다시 만들어 주세요.", Toast.LENGTH_LONG).show()
            return finish()
        }
        fullFace = typeface
        project.saveQueue.reviewRoleFonts { result ->
            if (isDestroyed) return@reviewRoleFonts
            roleFaces = result.getOrNull()?.takeIf { it.size == 3 }?.let { fonts ->
                runCatching {
                    fonts.mapIndexed { role, bytes ->
                        Typeface.Builder(File(reviewDir, "review-role$role-r${font.revision}.ttf").apply { writeBytes(bytes) }).build()
                    }
                }.getOrNull()
            }
            // 역할별 폰트가 있으면 칸마다 글자 전체 대신 세 겹으로 바꿔 그린다.
            cells.keys.forEach(::paint)
        }

        val tablet = isTablet
        val columns = if (tablet) 6 else 5
        val gap = dp(if (tablet) 10 else 8)
        val pad = dp(if (tablet) 24 else 12)

        val back = squareButton("‹") { finish() }
        val (titleBox, _, sub) = titleBlock("글자 검수", "")
        subView = sub!!
        rewriteButton = primaryButton("", if (tablet) 48 else 48, if (tablet) 16f else 15f) { rewrite() }
        nextButton = outlineButton("다음 단계 ›", 48, if (tablet) 16f else 15f) { makeFont() }
        val clear = textButton("모두 해제") { clearAll() }
        val toolbar = Toolbar(this)
        if (tablet) {
            toolbar.row(72, listOf(back, titleBox), listOf(rewriteButton, nextButton), divider = true)
        } else {
            toolbar.row(60, listOf(back, titleBox), listOf(clear))
            toolbar.row(64, emptyList(), listOf(rewriteButton, nextButton), divider = true)
        }

        val guide = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Theme.SURFACE)
            setPadding(pad, dp(12), pad, dp(12))
            addView(label("모양이 이상한 글자를 눌러 표시하세요. 만들지 못한 글자는 미리 표시해 두었어요.", 15f, Theme.SUB), LinearLayout.LayoutParams(0, -2, 1f))
            if (tablet) addView(clear)
        }

        val grid = GridLayout(this).apply { columnCount = columns }
        for (c in chars) {
            val glyph = glyphLayers(c, if (tablet) 46f else 30f)
            val badge = TextView(this).apply {
                setTextSize(android.util.TypedValue.COMPLEX_UNIT_SP, if (tablet) 12f else 10f)
                setTextColor(Theme.ACCENT)
                gravity = Gravity.CENTER
            }
            val cell = SquareFrame(this).apply {
                glyph.forEach { addView(it, FrameLayout.LayoutParams(-1, -1)) }
                addView(badge, FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.END).apply { setMargins(0, dp(4), dp(6), 0) })
                setOnClickListener { showChips(c) }
            }
            cells[c] = cell to glyph
            badges[c] = badge
            grid.addView(
                cell,
                GridLayout.LayoutParams(GridLayout.spec(GridLayout.UNDEFINED, 1f), GridLayout.spec(GridLayout.UNDEFINED, 1f)).apply {
                    width = 0
                    setMargins(gap / 2, gap / 2, gap / 2, gap / 2)
                },
            )
        }
        setContentView(
            LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundColor(Theme.BG)
                padForSystemBars()
                addView(toolbar, LinearLayout.LayoutParams(-1, -2))
                if (tablet) addView(guide, LinearLayout.LayoutParams(-1, -2))
                addView(
                    ScrollView(this@ReviewActivity).apply { setPadding(pad - gap / 2, dp(12), pad - gap / 2, dp(12)); clipToPadding = false; addView(grid) },
                    LinearLayout.LayoutParams(-1, 0, 1f),
                )
            },
        )
        cells.keys.forEach(::paint)
        refresh()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putIntegerArrayList(STATE_SELECTED, ArrayList(selected))
    }

    private val roleNames = listOf("초성", "중성", "종성")

    /** 고른 조각을 저장소에 적는다. 앱이 종료돼도 같은 선택으로 검수 화면이 다시 열린다. */
    private fun saveSelection() {
        (application as SongeulkkolApp).project(key).setProgress(Progress(Stage.REVIEW, selected = selected.toList(), touched = true))
    }

    /** 글자 하나를 같은 칸에 겹쳐 그릴 글자판 4장: 글자 전체 1장, 초·중·종성 3장. 어느 쪽을 보일지는 [paintLayers]가 정한다. */
    private fun glyphLayers(c: String, sp: Float): List<TextView> = List(4) {
        TextView(this).apply {
            text = c
            setTextSize(android.util.TypedValue.COMPLEX_UNIT_SP, sp)
            setTextColor(Theme.INK)
            typeface = fullFace
            gravity = Gravity.CENTER
            includeFontPadding = false
        }
    }

    /** 역할별 폰트가 있으면 세 겹을 조각마다 칠하고, 없으면 글자 전체를 하나라도 골랐을 때 칠한다. */
    private fun paintLayers(c: String, layers: List<TextView>) {
        val ids = slotsOf[c] ?: return
        // 만들지 못한 글자는 역할별 폰트에 없어 세 겹이 모두 시스템 글꼴로 글자 전체를 덧그리므로 글자 전체로 칠한다.
        val faces = if (c in missing) null else roleFaces
        layers[0].visibility = if (faces == null) View.VISIBLE else View.INVISIBLE
        layers[0].setTextColor(if (ids.any { it in selected }) Theme.ACCENT else Theme.INK)
        for (role in 0..2) {
            val layer = layers[role + 1]
            // 그 역할이 없는 글자(받침 없는 음절의 종성)는 폰트에 없어 시스템 글꼴이 글자 전체를 덧그리므로 숨긴다.
            layer.visibility = if (faces == null || ids[role] < 0) View.INVISIBLE else View.VISIBLE
            if (faces != null) layer.typeface = faces[role]
            layer.setTextColor(if (ids[role] in selected) Theme.ACCENT else Theme.INK)
        }
    }

    /** 칩을 누를 때마다 바로 적용한다. 같은 조각을 가진 모든 칸과 열려 있는 큰 글자를 함께 다시 칠한다. */
    private fun toggleSlot(id: Int) {
        if (!selected.remove(id)) selected.add(id)
        saveSelection()
        cells.keys.forEach(::paint)
        openGlyph?.let { (c, layers) -> paintLayers(c, layers) }
        refresh()
    }

    /** 칸을 누르면 큰 글자와 초·중·종성 칩을 띄운다. 확인 버튼은 없고, 바깥을 누르면 닫히며 선택은 그대로다. */
    private fun showChips(c: String) {
        val ids = slotsOf[c] ?: return
        val big = glyphLayers(c, 96f)
        val frame = FrameLayout(this).apply { big.forEach { addView(it, FrameLayout.LayoutParams(-1, -1)) } }
        val chips = LinearLayout(this).apply { gravity = Gravity.CENTER }
        val chipViews = mutableListOf<TextView>()
        fun paintChips() = chipViews.forEachIndexed { k, chip ->
            val role = (0..2).filter { ids[it] >= 0 }[k]
            val on = ids[role] in selected
            chip.background = if (on) roundRect(Theme.SELECTED_BG, 12f, Theme.ACCENT, 2f) else roundRect(Theme.SURFACE, 12f, Theme.LINE)
            chip.setTextColor(if (on) Theme.ACCENT else Theme.INK)
        }
        for (role in 0..2) {
            if (ids[role] < 0) continue
            val chip = label(roleNames[role], 16f, Theme.INK, bold = true).apply {
                gravity = Gravity.CENTER
                setOnClickListener { toggleSlot(ids[role]); paintChips() }
            }
            chipViews += chip
            chips.addView(chip, LinearLayout.LayoutParams(dp(72), dp(44)).apply { setMargins(dp(4), 0, dp(4), 0) })
        }
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            addView(frame, LinearLayout.LayoutParams(dp(140), dp(140)))
            addView(label("이상한 부분을 모두 눌러 표시하세요", 14f, Theme.SUB), LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(8) })
            addView(chips, LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(12) })
        }
        openGlyph = c to big
        paintLayers(c, big)
        paintChips()
        showPopover(content, cells[c]?.first, 300).setOnDismissListener { openGlyph = null }
    }

    private fun clearAll() {
        selected.clear()
        saveSelection()
        cells.keys.forEach(::paint)
        openGlyph?.let { (c, layers) -> paintLayers(c, layers) }
        refresh()
    }

    private fun paint(c: String) {
        val ids = slotsOf[c] ?: return
        val on = ids.any { it in selected }
        val (cell, layers) = cells[c] ?: return
        paintLayers(c, layers)
        cell.background = if (on) roundRect(Theme.SELECTED_BG, 10f, Theme.ACCENT, 3f) else roundRect(Theme.SURFACE, 10f, Theme.LINE)
        badges[c]?.apply {
            visibility = if (on) View.VISIBLE else View.GONE
            if (c in missing) {
                text = "못 만듦"
                background = null
            } else {
                // 어느 조각을 골랐는지 적는다(초·종 …).
                text = (0..2).filter { ids[it] in selected }.joinToString("·") { roleNames[it].take(1) }
                setTextColor(Color.WHITE)
                background = roundRect(Theme.ACCENT, 11f)
                minWidth = dp(22)
                minHeight = dp(22)
                setPadding(dp(6), 0, dp(6), 0)
            }
        }
    }

    private fun refresh() {
        val n = selected.size
        subView.text = if (isTablet) "${chars.size}자" else "${chars.size}자 · ${n}조각 표시"
        rewriteButton.text = if (isTablet) (if (n == 0) "다시 쓰기" else "표시한 ${n}조각 다시 쓰기") else "${n}조각 다시 쓰기"
        // 표시한 조각이 없으면 다시 쓸 것이 없다. 그대로 쓰려면 「다음 단계」.
        rewriteButton.enabledLook(n > 0)
    }

    /** 지금 폰트가 최종본이다. 미리보기·내보내기로 간다. 만들지 못한 글자는 시스템 글꼴로 보인다. */
    private fun makeFont() {
        (application as SongeulkkolApp).project(key).setProgress(Progress(Stage.DONE))
        startActivity(
            Intent(this, PreviewActivity::class.java)
                .putExtra(PreviewActivity.EXTRA_FAMILY, intent.getStringExtra(PreviewActivity.EXTRA_FAMILY) ?: "font")
                .putExtra(SongeulkkolApp.EXTRA_PROJECT, key),
        )
        finish()
    }

    /** 표시한 조각의 출처 글자만 다시 쓰러 간다. 다 쓰면 작성 화면이 바로 폰트를 다시 조합해 미리보기로 보낸다. */
    private fun rewrite() {
        rewriteButton.enabledLook(false)
        val app = application as SongeulkkolApp
        val project = app.project(key)
        project.saveQueue.rewriteSlots(selected.toList()) { result ->
            rewriteButton.enabledLook(selected.isNotEmpty())
            if (isDestroyed) return@rewriteSlots
            val list = result.getOrNull()?.toList().orEmpty()
            if (list.isEmpty() || !project.beginFix(list, "다시 쓰기", review = selected.toList())) {
                Toast.makeText(this, "다시 쓸 글자를 정하지 못했어요. 잠시 뒤 다시 눌러 주세요.", Toast.LENGTH_SHORT).show()
                return@rewriteSlots
            }
            // 홈에서 바로 검수를 열었으면 아래에 작성 화면이 없으므로 새로 연다(있으면 그 화면으로 돌아간다. 미리보기의 `openCapture`와 같다).
            startActivity(
                Intent(this, CaptureActivity::class.java)
                    .putExtra(SongeulkkolApp.EXTRA_PROJECT, key)
                    .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
            )
            finish()
        }
    }

    override fun onDestroy() {
        if (isFinishing) reviewDir.deleteRecursively()
        super.onDestroy()
    }

    private companion object {
        const val STATE_SELECTED = "selected"
    }
}
