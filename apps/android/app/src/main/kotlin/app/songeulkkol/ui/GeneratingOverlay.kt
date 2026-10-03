package app.songeulkkol.ui

import android.content.Context
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.SystemClock
import android.view.Gravity
import android.view.View
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView

/**
 * 생성 중 전체 화면(시안 1f). 단계 목록과 경과 시간을 보여 준다.
 * 모델은 진행률을 알려 주지 않으므로 퍼센트·남은 시간은 보여 주지 않는다(없는 숫자를 만들지 않는다).
 * 화면을 덮어 입력을 막고, 뒤로 가기는 작성 화면이 따로 막는다.
 */
class GeneratingOverlay(context: Context, title: String, heading: String, steps: List<String>) : FrameLayout(context) {
    private val started = SystemClock.elapsedRealtime()
    private val elapsed = context.label("", 16f, Theme.SUB)
    private val rows = mutableListOf<Pair<View, TextView>>()
    private var stage = 0

    private val stepLabels = steps

    private val tick = object : Runnable {
        override fun run() {
            elapsed.text = "${(SystemClock.elapsedRealtime() - started) / 1000}초 지남"
            postDelayed(this, 1000)
        }
    }

    init {
        setBackgroundColor(Theme.BG)
        isClickable = true
        isFocusable = true
        keepScreenOn = true
        val content = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(context.dp(40), context.dp(48), context.dp(40), 0)
            addView(context.label(title, 18f, serif = true, bold = true).apply { gravity = Gravity.CENTER }, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = context.dp(40) })
            addView(context.label(heading, 30f, serif = true, bold = true))
            addView(context.label("화면을 켜 둔 채 조금만 기다려 주세요. 다른 앱으로 나가면 멈출 수 있어요.", 16f, Theme.SUB), LinearLayout.LayoutParams(-1, -2).apply { topMargin = context.dp(10) })
            addView(
                LinearLayout(context).apply {
                    gravity = Gravity.CENTER_VERTICAL
                    addView(ProgressBar(context).apply { isIndeterminate = true }, LinearLayout.LayoutParams(context.dp(40), context.dp(40)))
                    addView(elapsed, LinearLayout.LayoutParams(-2, -2).apply { marginStart = context.dp(16) })
                },
                LinearLayout.LayoutParams(-1, -2).apply { topMargin = context.dp(36) },
            )
            val list = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
            for (s in steps) {
                val mark = View(context)
                val name = context.label(s, 16f)
                rows += mark to name
                list.addView(
                    LinearLayout(context).apply {
                        gravity = Gravity.CENTER_VERTICAL
                        addView(mark, LinearLayout.LayoutParams(context.dp(24), context.dp(24)).apply { marginEnd = context.dp(12) })
                        addView(name)
                    },
                    LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = context.dp(14) },
                )
            }
            addView(list, LinearLayout.LayoutParams(-1, -2).apply { topMargin = context.dp(40) })
        }
        addView(content, LayoutParams(-1, -1))
        render()
    }

    /** 지금 하는 단계(0부터). 앞 단계는 완료로 표시한다. */
    fun setStage(index: Int) {
        stage = index.coerceIn(0, stepLabels.size)
        render()
    }

    private fun render() {
        rows.forEachIndexed { i, (mark, name) ->
            mark.background = when {
                i < stage -> GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(Theme.OK) }
                i == stage -> GradientDrawable().apply { shape = GradientDrawable.OVAL; setStroke(context.dp(3), Theme.ACCENT); setColor(Color.TRANSPARENT) }
                else -> GradientDrawable().apply { shape = GradientDrawable.OVAL; setStroke(context.dp(1), Theme.OUTLINE); setColor(Color.TRANSPARENT) }
            }
            name.setTextColor(if (i > stage) Theme.FAINT else Theme.INK)
            name.typeface = context.dodum(bold = i == stage)
            name.text = if (i < stage) "✓ ${stepLabels[i]}" else stepLabels[i]
        }
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        tick.run()
    }

    override fun onDetachedFromWindow() {
        removeCallbacks(tick)
        super.onDetachedFromWindow()
    }
}
