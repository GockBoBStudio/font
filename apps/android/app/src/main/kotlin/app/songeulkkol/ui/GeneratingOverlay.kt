package app.songeulkkol.ui

import android.animation.ObjectAnimator
import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorFilter
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.RectF
import android.graphics.drawable.ClipDrawable
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.LayerDrawable
import android.os.SystemClock
import android.view.Gravity
import android.view.View
import android.view.animation.LinearInterpolator
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import java.nio.ByteBuffer
import kotlin.math.roundToInt
import kotlin.math.sqrt

/**
 * 생성 중 전체 화면(시안 1f). 제목줄, 지금 단계의 진행률(큰 퍼센트·막대·남은 시간), 만들어지는 글자가 채워지는 원고지, 단계 목록을 보여 준다.
 * 퍼센트·막대는 지금 단계가 실제로 마친 일의 수만 쓴다(단계마다 일의 양이 달라 전체를 하나로 합치지 않는다). 수를 모르는 단계는
 * 퍼센트 없이 끝없이 도는 막대다. 남은 시간은 그 단계의 지금까지 속도로 낸 어림이다.
 * 화면을 덮어 입력을 막고, 뒤로 가기는 작성 화면이 따로 막는다.
 */
class GeneratingOverlay(
    context: Context,
    title: String,
    heading: String,
    private val steps: List<String>,
    /** 만들어지는 글자를 채울 원고지를 보여 준다(글자를 새로 만들지 않는 단계에는 끈다). */
    showGlyphs: Boolean = true,
    /** 제목 아래 안내 문장. */
    note: String = DEFAULT_NOTE,
) : FrameLayout(context) {
    private val marks = mutableListOf<FrameLayout>()
    private val names = mutableListOf<TextView>()
    /** 지금 단계의 고리를 돌린다. 단계가 바뀌면 대상만 옮긴다. */
    private val spin = ObjectAnimator.ofFloat(null, View.ROTATION, 0f, 360f).apply {
        duration = 900
        interpolator = LinearInterpolator()
        repeatCount = ObjectAnimator.INFINITE
    }
    var stage = 0
        private set
    private var stageStarted = SystemClock.elapsedRealtime()

    private val percent = context.label("", if (context.isTablet) 84f else 60f, Theme.ACCENT, bold = true, serif = true)
    private val detail = context.label("", 16f, Theme.SUB)
    private val bar = ProgressBar(context, null, android.R.attr.progressBarStyleHorizontal).apply {
        isIndeterminate = true
        val radius = context.dp(7).toFloat()
        progressDrawable = LayerDrawable(
            arrayOf(
                GradientDrawable().apply { setColor(Theme.TRACK); cornerRadius = radius },
                ClipDrawable(GradientDrawable().apply { setColor(Theme.ACCENT); cornerRadius = radius }, Gravity.START, ClipDrawable.HORIZONTAL),
            ),
        ).apply {
            setId(0, android.R.id.background)
            setId(1, android.R.id.progress)
        }
        indeterminateTintList = ColorStateList.valueOf(Theme.ACCENT)
    }

    /** 원고지 칸. 만들어진 순서대로 앞에서부터 채운다. */
    private val cells = mutableListOf<ImageView>()
    private var filled = 0
    private val emptyCell = context.roundRect(Color.TRANSPARENT, 0f, Theme.GRID_SOFT, 1f)
    private val filledCell = context.roundRect(Theme.SURFACE, 0f, Theme.GRID_SOFT, 1f)

    /** 글자 이미지(흰 바탕·검은 획)를 알파 마스크(ALPHA_8)로 읽고 획 색을 입힌다: 알파를 뒤집고 색은 잉크색으로. */
    private val inkFilter = ColorMatrixColorFilter(
        ColorMatrix(
            floatArrayOf(
                0f, 0f, 0f, 0f, Color.red(Theme.INK).toFloat(),
                0f, 0f, 0f, 0f, Color.green(Theme.INK).toFloat(),
                0f, 0f, 0f, 0f, Color.blue(Theme.INK).toFloat(),
                0f, 0f, 0f, -1f, 255f,
            ),
        ),
    )

    init {
        setBackgroundColor(Theme.BG)
        isClickable = true
        isFocusable = true
        keepScreenOn = true
        fun <T> tablet(onTablet: T, onPhone: T) = if (context.isTablet) onTablet else onPhone
        val pad = context.dp(tablet(64, 24))
        val toolbar = Toolbar(context).apply {
            row(72, emptyList(), emptyList(), divider = true, center = context.label(title, 18f, serif = true, bold = true).apply { maxLines = 1 })
        }
        val content = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, context.dp(tablet(64, 36)), pad, 0)
            addView(context.label(heading, tablet(36f, 28f), serif = true, bold = true).apply { setLineSpacing(0f, 1.2f) })
            addView(context.label(note, 16f, Theme.SUB), LinearLayout.LayoutParams(-1, -2).apply { topMargin = context.dp(12) })
            addView(
                LinearLayout(context).apply {
                    gravity = Gravity.BOTTOM
                    addView(percent)
                    addView(detail, LinearLayout.LayoutParams(-2, -2).apply { marginStart = context.dp(16); bottomMargin = context.dp(8) })
                },
                LinearLayout.LayoutParams(-1, -2).apply { topMargin = context.dp(24) },
            )
            addView(bar, LinearLayout.LayoutParams(-1, context.dp(14)).apply { topMargin = context.dp(8) })
            if (showGlyphs) addView(manuscript(pad), LinearLayout.LayoutParams(-2, -2).apply { topMargin = context.dp(tablet(40, 24)) })
            val list = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
            for (s in steps) {
                val mark = FrameLayout(context)
                val name = context.label(s, 16f)
                marks += mark
                names += name
                list.addView(
                    LinearLayout(context).apply {
                        gravity = Gravity.CENTER_VERTICAL
                        addView(mark, LinearLayout.LayoutParams(context.dp(24), context.dp(24)).apply { marginEnd = context.dp(12) })
                        addView(name)
                    },
                    LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = context.dp(14) },
                )
            }
            addView(list, LinearLayout.LayoutParams(-1, -2).apply { topMargin = context.dp(tablet(40, 24)) })
        }
        addView(
            LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                addView(toolbar, LinearLayout.LayoutParams(-1, -2))
                // 가로 화면처럼 낮으면 단계 목록이 화면 밖으로 밀려 스크롤로 본다.
                addView(ScrollView(context).apply { addView(content) }, LinearLayout.LayoutParams(-1, -1))
            },
            LayoutParams(-1, -1),
        )
        render()
    }

    private fun manuscript(pad: Int): View {
        // 시안(800dp 폭)은 칸이 약 56dp다. 가로 화면처럼 넓으면 칸만 커져 단계 목록이 밀려나므로 상한을 둔다.
        val cell = minOf((resources.displayMetrics.widthPixels - 2 * pad - 4) / COLUMNS, context.dp(64))
        val grid = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            background = context.roundRect(Color.TRANSPARENT, 0f, Theme.GRID, 2f)
        }
        repeat(ROWS) {
            val line = LinearLayout(context)
            repeat(COLUMNS) {
                val view = ImageView(context).apply {
                    scaleType = ImageView.ScaleType.FIT_CENTER
                    setPadding(cell / 10, cell / 10, cell / 10, cell / 10)
                    colorFilter = inkFilter
                    background = emptyCell.constantState!!.newDrawable()
                }
                cells += view
                line.addView(view, LinearLayout.LayoutParams(cell, cell))
            }
            grid.addView(line)
        }
        return grid
    }

    /** 만들어진 글자(정사각, 흰 바탕·검은 획)를 다음 빈 칸에 채운다(메인 스레드). 칸이 다 차면 무시한다. */
    fun addGlyph(gray: ByteArray) {
        val view = cells.getOrNull(filled) ?: return
        val size = sqrt(gray.size.toDouble()).roundToInt()
        view.setImageBitmap(Bitmap.createBitmap(size, size, Bitmap.Config.ALPHA_8).apply { copyPixelsFromBuffer(ByteBuffer.wrap(gray)) })
        view.background = filledCell.constantState!!.newDrawable()
        filled++
    }

    /** 지금 하는 단계(0부터). 앞 단계는 완료로 표시한다. 새 단계는 수를 모르는 상태로 시작한다. */
    fun setStage(index: Int) {
        stage = index.coerceIn(0, steps.size)
        stageStarted = SystemClock.elapsedRealtime()
        bar.isIndeterminate = true
        percent.text = ""
        detail.text = ""
        render()
    }

    /** 지금 단계에서 `total` 중 `done`을 마쳤다(메인 스레드). */
    fun setProgress(done: Int, total: Int) {
        if (total <= 0) return
        val shown = done.coerceIn(0, total)
        bar.isIndeterminate = false
        bar.max = total
        bar.progress = shown
        percent.text = "${shown * 100 / total}%"
        val seconds = (SystemClock.elapsedRealtime() - stageStarted) / 1000.0
        // 막 시작한 때는 속도를 믿을 수 없어 시간을 내지 않는다.
        val left = if (shown > 0 && seconds >= MIN_SECONDS_FOR_ETA) (seconds * (total - shown) / shown).toLong() else null
        detail.text = listOfNotNull(left?.let { "약 ${it}초 남음" }, "%,d / %,d자".format(shown, total)).joinToString(" · ")
    }

    private fun render() {
        spin.cancel()
        marks.forEachIndexed { i, mark ->
            mark.removeAllViews()
            mark.rotation = 0f
            when {
                i < stage -> {
                    mark.background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(Theme.OK) }
                    mark.addView(context.label("✓", 13f, Color.WHITE).apply { gravity = Gravity.CENTER }, LayoutParams(-1, -1))
                }
                i == stage -> {
                    mark.background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setStroke(context.dp(3), Theme.ACCENT); setColor(Color.TRANSPARENT) }
                    // 빈 부분이 한 구간 있는 고리가 돈다(시안).
                    mark.addView(View(context).apply { background = Gap(context.dp(3).toFloat()) }, LayoutParams(-1, -1))
                    spin.target = mark
                    spin.start()
                }
                else -> mark.background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setStroke(context.dp(1), Theme.OUTLINE); setColor(Color.TRANSPARENT) }
            }
            names[i].setTextColor(if (i > stage) Theme.FAINT else Theme.INK)
            names[i].typeface = context.dodum(bold = i == stage)
        }
    }

    /** 고리 위에 트랙색 호 한 구간을 덧그려 도는 고리가 끊겨 보이게 한다. */
    private class Gap(private val width: Float) : Drawable() {
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            color = Theme.TRACK
            strokeWidth = width
        }

        override fun draw(canvas: Canvas) {
            canvas.drawArc(RectF(bounds).apply { inset(width / 2, width / 2) }, -45f, 90f, false, paint)
        }

        override fun setAlpha(alpha: Int) { paint.alpha = alpha }
        override fun setColorFilter(colorFilter: ColorFilter?) { paint.colorFilter = colorFilter }
        @Deprecated("Deprecated in Java")
        override fun getOpacity() = PixelFormat.TRANSLUCENT
    }

    override fun onDetachedFromWindow() {
        spin.cancel()
        super.onDetachedFromWindow()
    }

    companion object {
        private const val COLUMNS = 12
        private const val ROWS = 5
        /** 원고지 칸 수. */
        const val CELLS = COLUMNS * ROWS
        private const val MIN_SECONDS_FOR_ETA = 3
        const val DEFAULT_NOTE = "화면을 켜 둔 채 조금만 기다려 주세요. 다른 앱으로 나가면 멈출 수 있어요."
    }
}
