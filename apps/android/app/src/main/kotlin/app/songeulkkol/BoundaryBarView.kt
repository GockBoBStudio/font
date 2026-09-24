package app.songeulkkol

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.view.MotionEvent
import android.view.View
import app.songeulkkol.capture.dragBoundary
import app.songeulkkol.capture.grabHandle
import app.songeulkkol.capture.inOrder
import app.songeulkkol.capture.roleAt
import app.songeulkkol.capture.validBoundaries
import uniffi.ink_contract.Role
import kotlin.math.roundToInt

/**
 * 경계 막대(JAMO_PIPELINE 4절). 현재 표본의 획 수만큼 칸을 두고 칸마다 획 번호를 역할 색으로 칠한다.
 * 역할 경계마다 손잡이가 있다(받침 있는 음절 2개, 없는 음절 1개). 손잡이 가까이에서 끌면 칸 경계에 붙어 움직이며
 * 규칙은 `grabHandle`·`dragBoundary`를 따른다. 손을 뗐을 때 경계가 바뀌었으면 [onBoundaries]로 알린다.
 */
class BoundaryBarView(context: Context, private val roleColors: Map<Role, Int>) : View(context) {
    private val density = resources.displayMetrics.density
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val text = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        textSize = 14 * density
        color = Color.WHITE
    }
    private val handlePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.DKGRAY }
    private val frame = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 2 * density
    }
    private val rect = RectF()

    /** 세션이 보여 준 역할과 그 경계. 끌기를 취소하면 이 경계로 돌아간다. */
    private var roles: List<Role> = emptyList()
    private var shownFirst = 0
    private var shownSecond = 0
    private var ordered = true
    private var hasFinal = false
    private var uncertain = false
    /** 끄는 중인 손잡이 위치(앞에서부터 몇 획 뒤). 받침 없는 음절은 두 번째가 늘 획 수다. 칸 색은 이 경계를 따른다. */
    private var first = 0
    private var second = 0
    private var dragging = 0

    /** 손을 뗀 뒤의 경계(`CaptureSession.setBoundaries`의 인자). */
    var onBoundaries: ((first: Int, second: Int) -> Unit)? = null

    /**
     * 획 역할(확정 순서)을 보여 준다. `uncertain`이면 테두리로 확인을 권한다.
     * 역할 순서가 섞여 있으면(단계 입력으로 복원) 경계로 나타낼 수 없으므로 칸마다 실제 역할 색만 칠하고 손잡이를 두지 않는다.
     */
    fun show(roles: List<Role>, hasFinal: Boolean, uncertain: Boolean) {
        this.roles = roles
        this.hasFinal = hasFinal
        this.uncertain = uncertain
        ordered = inOrder(roles)
        shownFirst = roles.count { it == Role.L }
        shownSecond = shownFirst + roles.count { it == Role.V }
        first = shownFirst
        second = shownSecond
        dragging = 0
        invalidate()
    }

    /**
     * 한 획뿐이면 초성밖에 될 수 없어 손잡이를 두지 않는다. 단계 입력으로 복원해 중간 역할이 빈 표본(`[초성][종성]`)도
     * 막대가 놓일 수 없는 경계라 손잡이를 두지 않는다.
     */
    private val hasHandles get() =
        roles.size >= 2 && ordered && validBoundaries(shownFirst, shownSecond, roles.size, hasFinal)

    private val cellWidth get() = width.toFloat() / roles.size.coerceAtLeast(1)

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        setMeasuredDimension(getDefaultSize(suggestedMinimumWidth, widthMeasureSpec), (BAR_DP * density).roundToInt())
    }

    override fun onDraw(canvas: Canvas) {
        val w = cellWidth
        val gap = 2 * density
        val alpha = if (isEnabled) 255 else 96
        for (i in roles.indices) {
            fill.color = roleColors.getValue(if (ordered) roleAt(i, first, second) else roles[i])
            fill.alpha = alpha
            rect.set(i * w + gap, gap, (i + 1) * w - gap, height - gap)
            canvas.drawRoundRect(rect, 4 * density, 4 * density, fill)
            canvas.drawText("${i + 1}", rect.centerX(), rect.centerY() - (text.ascent() + text.descent()) / 2, text)
        }
        if (hasHandles) {
            handle(canvas, first)
            if (hasFinal) handle(canvas, second)
        }
        if (uncertain && roles.isNotEmpty()) {
            frame.color = Color.rgb(255, 149, 0)
            rect.set(frame.strokeWidth / 2, frame.strokeWidth / 2, width - frame.strokeWidth / 2, height - frame.strokeWidth / 2)
            canvas.drawRoundRect(rect, 4 * density, 4 * density, frame)
        }
    }

    private fun handle(canvas: Canvas, at: Int) {
        val x = at * cellWidth
        val half = HANDLE_DP * density / 2
        rect.set(x - half, 0f, x + half, height.toFloat())
        canvas.drawRoundRect(rect, half, half, handlePaint)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (!isEnabled || !hasHandles) return false
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                // 손잡이 가까이에서 시작한 끌기만 받는다. 막대를 스치거나 칸을 눌러도 역할이 바뀌지 않게 한다.
                val reach = maxOf(0.5f, TOUCH_DP * density / cellWidth)
                dragging = grabHandle((event.x / cellWidth).toDouble(), reach.toDouble(), first, second, hasFinal)
                if (dragging == 0) return false
                parent.requestDisallowInterceptTouchEvent(true)
            }
            MotionEvent.ACTION_MOVE -> move(event.x)
            MotionEvent.ACTION_UP -> {
                move(event.x)
                dragging = 0
                // 제자리에 놓으면 알리지 않는다. 알리면 세션이 모든 획의 역할을 고정한다.
                if (first != shownFirst || second != shownSecond) onBoundaries?.invoke(first, second)
            }
            MotionEvent.ACTION_CANCEL -> cancelDrag()
        }
        return true
    }

    /** 끄는 중에 펜이 닿아 막히면 손을 떼는 이벤트가 오지 않는다. 끌던 경계는 버리고 보여 준 역할로 돌아간다. */
    override fun setEnabled(enabled: Boolean) {
        super.setEnabled(enabled)
        if (!enabled && dragging != 0) cancelDrag()
    }

    private fun cancelDrag() = show(roles, hasFinal, uncertain)

    /** 끄는 손잡이를 `x`에 가까운 칸 경계로 옮긴다. */
    private fun move(x: Float) {
        val (f, s) = dragBoundary(dragging, (x / cellWidth).roundToInt(), first, second, roles.size)
        first = f
        second = s
        invalidate()
    }

    private companion object {
        const val BAR_DP = 44f
        const val HANDLE_DP = 10f
        /** 손잡이를 잡을 수 있는 최소 반경. 칸이 좁아도 손가락으로 잡힌다. */
        const val TOUCH_DP = 24f
    }
}
