package app.songeulkkol

import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import android.widget.BaseAdapter
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.addCallback
import app.songeulkkol.ui.Theme
import app.songeulkkol.ui.Toolbar
import app.songeulkkol.ui.dp
import app.songeulkkol.ui.label
import app.songeulkkol.ui.squareButton
import app.songeulkkol.ui.titleBlock
import org.json.JSONObject

/**
 * 오픈소스 라이선스 고지. 목록에서 누르면 그 항목의 전문을 보인다.
 * 내용은 `assets/notices.json`(scripts/gen_notices.py가 만든다): items[{name, version, license, text}], texts[전문].
 */
class LicensesActivity : ComponentActivity() {
    private class Item(val name: String, val version: String, val license: String, val text: Int)

    private lateinit var items: List<Item>
    private lateinit var texts: List<String>
    private lateinit var title: TextView
    private lateinit var body: ViewGroup
    private lateinit var list: ListView
    private var detail: View? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val json = JSONObject(assets.open("notices.json").bufferedReader().use { it.readText() })
        val arr = json.getJSONArray("items")
        items = (0 until arr.length()).map { i ->
            arr.getJSONObject(i).let { Item(it.getString("name"), it.getString("version"), it.getString("license"), it.getInt("text")) }
        }
        val t = json.getJSONArray("texts")
        texts = (0 until t.length()).map(t::getString)

        val (titleBox, titleView, _) = titleBlock(LIST_TITLE)
        title = titleView
        val toolbar = Toolbar(this).apply { row(60, listOf(squareButton("‹") { back() }, titleBox), emptyList(), divider = true) }
        list = ListView(this).apply {
            divider = null
            adapter = ItemAdapter()
            setOnItemClickListener { _, _, pos, _ -> open(items[pos]) }
        }
        body = LinearLayout(this).apply { addView(list, LinearLayout.LayoutParams(-1, -1)) }
        setContentView(
            LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundColor(Theme.BG)
                padForSystemBars()
                addView(toolbar, LinearLayout.LayoutParams(-1, -2))
                addView(body, LinearLayout.LayoutParams(-1, 0, 1f))
            },
        )
        onBackPressedDispatcher.addCallback(this) { back() }
    }

    private fun open(item: Item) {
        val text = TextView(this).apply {
            text = texts[item.text]
            textSize = 13f
            setTextColor(Theme.INK)
            setTextIsSelectable(true)
            setPadding(dp(20), dp(16), dp(20), dp(32))
        }
        detail = ScrollView(this).apply { addView(text) }
        body.removeAllViews()
        body.addView(detail, LinearLayout.LayoutParams(-1, -1))
        title.text = item.name
    }

    private fun back() {
        if (detail == null) return finish()
        detail = null
        body.removeAllViews()
        body.addView(list, LinearLayout.LayoutParams(-1, -1))
        title.text = LIST_TITLE
    }

    private inner class ItemAdapter : BaseAdapter() {
        override fun getCount() = items.size
        override fun getItem(position: Int) = items[position]
        override fun getItemId(position: Int) = position.toLong()

        override fun getView(position: Int, convertView: View?, parent: ViewGroup): View {
            val row = convertView as? LinearLayout ?: LinearLayout(this@LicensesActivity).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(20), dp(12), dp(20), dp(12))
                addView(label("", 15f, Theme.INK))
                addView(label("", 13f, Theme.SUB))
            }
            val item = items[position]
            (row.getChildAt(0) as TextView).text = if (item.version.isEmpty()) item.name else "${item.name} ${item.version}"
            (row.getChildAt(1) as TextView).text = item.license
            return row
        }
    }

    private companion object {
        const val LIST_TITLE = "오픈소스 라이선스"
    }
}
