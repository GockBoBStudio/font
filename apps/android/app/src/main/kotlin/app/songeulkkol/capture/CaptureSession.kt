package app.songeulkkol.capture

import java.util.UUID
import kotlin.math.abs
import uniffi.ink_contract.Command
import uniffi.ink_contract.Role
import uniffi.ink_contract.RoleAssignment
import uniffi.ink_contract.Stroke
import uniffi.ink_contract.SyllableLayout
import uniffi.mobile_bridge.ResumeState
import uniffi.mobile_bridge.RoleCosts
import uniffi.mobile_bridge.aiReferenceGroup
import uniffi.mobile_bridge.decompose
import uniffi.mobile_bridge.experimentGroup
import uniffi.mobile_bridge.guideRegions
import uniffi.mobile_bridge.roleCosts
import uniffi.mobile_bridge.sampleGroups
import uniffi.mobile_bridge.segmentStrokes

/** 캔버스 좌표의 사각형(px, y 아래). `android.graphics.RectF`는 JVM 테스트에서 쓸 수 없어 따로 둔다. */
data class CellRect(val left: Double, val top: Double, val width: Double, val height: Double) {
    val isEmpty: Boolean get() = width <= 0 || height <= 0
}

/** 작성할 표본 하나. 역할 목록과 배치는 Rust 분해 결과로 정한다. */
data class SampleSpec(
    val syllable: UInt,
    val character: String,
    val sampleId: String,
    val layout: SyllableLayout,
    /** 입력 순서. 받침이 없으면 L·V만. */
    val roles: List<Role>,
    /** 역할별 표시용 자모. */
    val jamo: Map<Role, String>,
    /** 진행 표시용 표본 그룹 이름. 예: `A`, `M·보완`. 그룹 없이 만든 표본은 `null`. */
    val groupLabel: String? = null,
) {
    companion object {
        fun of(character: Char, groupLabel: String? = null): SampleSpec? {
            val codepoint = character.code.toUInt()
            val d = decompose(codepoint) ?: return null
            val jamo = buildMap {
                put(Role.L, d.lChar)
                put(Role.V, d.vChar)
                d.tChar?.let { put(Role.T, it) }
            }
            return SampleSpec(
                syllable = codepoint,
                character = character.toString(),
                // 코드포인트 기반이라 재실행해도 같다. iOS와 같은 ID를 쓴다.
                sampleId = "sample-%04X".format(character.code),
                layout = d.layout,
                roles = if (d.tChar == null) listOf(Role.L, Role.V) else listOf(Role.L, Role.V, Role.T),
                jamo = jamo,
                groupLabel = groupLabel,
            )
        }

        /** 작성 표본 목록. Rust `sample_groups`(A–L 기본, M 받침 보완)의 순서 그대로다. iOS와 같다. */
        val standard: List<SampleSpec> by lazy {
            sampleGroups().flatMap { g -> g.syllables.map { of(Char(it.toInt()), g.label)!! } }
        }

        /** AI 생성 참고 36자(Rust `ai_reference_group`). 앱의 기본 작성 목록이다(TODO 0단계). iOS는 아직 없다. */
        val aiReferences: List<SampleSpec> by lazy {
            val g = aiReferenceGroup()
            g.syllables.map { of(Char(it.toInt()), g.label)!! }
        }

        /** 손글씨 실험 목록: 표준 목록 뒤에 Rust `experiment_group`(X·실험). debug 빌드의 실험 프로젝트만 쓴다. */
        val experiment: List<SampleSpec> by lazy {
            val g = experimentGroup()
            standard + g.syllables.map { of(Char(it.toInt()), g.label)!! }
        }

        /** TODO 1단계 프로토타입: 배치 6종 + 겹받침. 테스트·기준 fixture용. */
        val prototype: List<SampleSpec> by lazy { "가고과각국곽값".mapNotNull(::of) }
    }
}

/** 펜 다운 시점에 고정하는 획 문맥. `role`은 임시 값이며 확정할 때 획 전체를 다시 나눠 정한다. */
data class StrokeContext(
    val sampleId: String,
    val role: Role,
    val syllable: UInt,
    val layout: SyllableLayout,
    /** 음절 칸의 캔버스 좌표. 확대·스크롤이 없으므로 획 동안 바뀌지 않는다. */
    val cellRect: CellRect,
    /** 잉크 도구 폭(캔버스 px). */
    val toolWidth: Double,
)

sealed class CaptureSessionException : Exception() {
    /** 획을 쓰는 중에는 표본을 바꾸거나 획을 지우지 않는다. */
    class StrokeInProgress : CaptureSessionException()

    /** 역할에 획이 없다. 사용자 확인 후 `force = true`로 다시 호출한다. */
    class RoleEmpty(val role: Role) : CaptureSessionException()

    class NoMoreSamples : CaptureSessionException()
}

/** 획을 확정하며 만든 명령. 새 획 저장과, 다시 나눈 결과 역할이 바뀐 앞 획들의 재배정(없으면 `null`). */
data class Committed(val commit: Command.CommitStroke, val reassign: Command.AssignRoles?) {
    /** 함께 저장할 명령 묶음(`SaveQueue.enqueue`). */
    val commands: List<Command> get() = listOfNotNull(commit, reassign)
}

/** 음절을 마칠 때 사용자에게 확인을 요청한다. `reassign`은 모든 역할을 채우려 다시 나눠 바뀐 역할(없으면 `null`). */
data class Review(val reassign: Command.AssignRoles?)

/**
 * 표본 전환, 한 번에 쓴 획의 역할 나누기, 공통 명령 생성을 담당하는 UI 없는 상태 기계. 메인 스레드에서만 쓴다.
 *
 * 역할은 버튼으로 정하지 않는다. 획을 확정할 때마다 그 표본의 획 전체를 순서대로 다시 나눈다(Rust `font_core::segment`,
 * JAMO_PIPELINE 4절). 경계 막대로 고친 획과 저장소에서 복원한 획은 고정해 두고, 그 뒤에 쓴 획만 나눈다.
 * 역할이 바뀐 획은 곧바로 `AssignRoles`로 저장하므로 저장소가 늘 화면과 같은 역할을 갖는다. iOS `CaptureSession`과 같다.
 */
class CaptureSession(val samples: List<SampleSpec>) {
    /** 확정 순서대로의 획. 비용은 이 화면에서 쓴 획만 있다(복원한 획은 고정이라 다시 나누지 않는다). */
    private class Written(val id: String, var role: Role, val costs: RoleCosts?)

    private class SampleStrokes {
        val strokes = mutableListOf<Written>()
        /** 앞에서부터 역할을 고정한 획 수. */
        var pinned = 0
        /** 음절을 마칠 때 나눈 결과의 2위 후보와의 비용 차이. 쓰는 중이거나 고정한 뒤에는 무한대. */
        var margin = Double.POSITIVE_INFINITY
        /** 마칠 때 확인을 요청했다. 획이 바뀌면 다시 요청한다. */
        var reviewed = false
    }

    init {
        require(samples.isNotEmpty())
    }

    var sampleIndex = 0
        private set

    /** 펜 다운 때 고정한 문맥. 도구 사용이 끝나면 비운다. */
    private var pendingContext: StrokeContext? = null
    val isStrokeActive: Boolean get() = pendingContext != null
    private var nextOrder = mutableMapOf<String, UInt>()
    private var written = mutableMapOf<String, SampleStrokes>()

    /**
     * 저장소의 이어 쓰기 상태로 순서 번호와 표본별 획을 복원하고, 첫 미완료 표본으로 이동한다.
     * 순서 번호는 저장소가 실행 취소된 획까지 포함해 계산하므로 다시 쓰이지 않는다. 복원한 획의 역할은 모두 고정한다.
     */
    fun restore(state: ResumeState) {
        nextOrder = state.nextOrder.associate { it.sampleId to it.next }.toMutableMap()
        written = mutableMapOf()
        for (s in state.active.sortedBy { it.order }) {
            written.getOrPut(s.sampleId, ::SampleStrokes).strokes += Written(s.strokeId, s.role, null)
        }
        for (w in written.values) w.pinned = w.strokes.size
        pendingContext = null
        val firstIncomplete = samples.indexOfFirst { sample -> sample.roles.any { role -> strokeIds(sample, role).isEmpty() } }
        sampleIndex = if (firstIncomplete >= 0) firstIncomplete else samples.size - 1
    }

    val currentSample: SampleSpec get() = samples[sampleIndex]
    private val current: SampleStrokes? get() = written[currentSample.sampleId]

    /** 현재 표본의 획 역할(확정 순서). 경계 막대와 획 색칠에 쓴다. */
    val currentRoles: List<Role> get() = current?.strokes?.map { it.role }.orEmpty()

    /** 현재 표본의 획 ID(확정 순서). */
    val currentStrokeIds: List<String> get() = current?.strokes?.map { it.id }.orEmpty()

    /** 획을 하나라도 쓴 표본(목록 순서). 여러 글자를 한 번에 쓰는 고치기에서 쓴 글자만 가려낸다. */
    val writtenSamples: List<SampleSpec> get() = samples.filter { written[it.sampleId]?.strokes?.isNotEmpty() == true }

    /** 현재 표본의 역할을 경계 막대로 나타낼 수 있는지([fitsBar]). 아니면(단계 입력으로 복원) 막대로 고칠 수 없다. */
    val rolesFitBar: Boolean get() = fitsBar(currentRoles, currentSample.layout.hasFinal)

    /**
     * 음절을 마칠 때 나눈 결과가 2위 후보와 거의 비겨 경계 막대로 확인을 권하는지. 쓰는 중에는 후보가 많아 여백이
     * 다르게 분포하므로 보지 않는다. 실기기 19자(`segment_eval`, 마칠 때 기준)에서 틀린 음절의 여백은 0.008,
     * 맞힌 음절은 0.013부터였다.
     */
    val needsCheck: Boolean get() = (current?.margin ?: Double.POSITIVE_INFINITY) < UNCERTAIN_MARGIN

    private companion object {
        const val UNCERTAIN_MARGIN = 0.02
        val ZERO_COSTS = RoleCosts(0.0, 0.0, 0.0)
    }

    private fun strokeIds(sample: SampleSpec, role: Role) =
        written[sample.sampleId]?.strokes?.filter { it.role == role }?.map { it.id }.orEmpty()

    // 획

    /** 펜 다운. 표본·음절 칸을 이 시점에 고정해 돌려준다. 역할은 임시로 직전 획의 역할이며 확정할 때 다시 정한다. */
    fun beginStroke(cellRect: CellRect, toolWidth: Double): StrokeContext {
        val s = currentSample
        val role = current?.strokes?.lastOrNull()?.role ?: Role.L
        return StrokeContext(s.sampleId, role, s.syllable, s.layout, cellRect, toolWidth).also { pendingContext = it }
    }

    /** 도구 사용 종료. 확정되지 않은(취소된) 획의 문맥은 버린다. */
    fun endStroke() {
        pendingContext = null
    }

    /**
     * 확정 획을 기록하고 저장할 명령을 만든다. 획 ID·순서는 앱이 부여한다.
     * 표본의 획을 다시 나눠 새 획은 정한 역할로 저장하고, 역할이 바뀐 앞 획은 재배정 명령으로 돌려준다.
     */
    fun commit(context: StrokeContext, convert: (strokeId: String, order: UInt) -> Stroke): Committed {
        val order = nextOrder[context.sampleId] ?: 0u
        nextOrder[context.sampleId] = order + 1u
        val stroke = convert("${context.sampleId}-${UUID.randomUUID()}", order)
        val sample = written.getOrPut(context.sampleId, ::SampleStrokes)
        val added = Written(stroke.strokeId, stroke.role, roleCosts(stroke))
        sample.strokes += added
        sample.reviewed = false
        val changed = resegment(sample, context.syllable, complete = false)
        return Committed(
            Command.CommitStroke(stroke.copy(role = added.role)),
            reassign(context.sampleId, changed.filter { it !== added }),
        )
    }

    /**
     * 고정하지 않은 획을 다시 나누고 역할이 바뀐 획을 돌려준다. 조건에 맞는 경계가 없으면 그대로 둔다.
     * 구역 표에 없는 음절은 위치 비용 없이 획 순서와 획수로만 나눈다.
     */
    private fun resegment(sample: SampleStrokes, syllable: UInt, complete: Boolean): List<Written> {
        // 고정한 획의 위치 비용은 결과에 영향이 없으므로 0으로 채운다(고정 역할과 획수만 따진다).
        val costs = sample.strokes.mapIndexed { i, w -> w.costs.takeIf { i >= sample.pinned } ?: ZERO_COSTS }
        // 단계 입력으로 복원한 획은 역할 순서가 섞여 있을 수 있다. 역할별 획수만 같으면 되므로 정렬해 넘기고,
        // 고정한 획의 실제 역할은 결과로 덮지 않는다.
        val pinned = sample.strokes.take(sample.pinned).map { it.role }.sorted()
        val result = segmentStrokes(costs, syllable, pinned, complete)
        sample.margin = result?.margin?.takeIf { complete } ?: Double.POSITIVE_INFINITY
        if (result == null) return emptyList()
        return sample.strokes.zip(result.roles).drop(sample.pinned)
            .filter { (w, role) -> w.role != role }
            .map { (w, role) -> w.also { it.role = role } }
    }

    private fun reassign(sampleId: String, changed: List<Written>): Command.AssignRoles? =
        changed.takeIf { it.isNotEmpty() }?.let { c -> Command.AssignRoles(sampleId, c.map { RoleAssignment(it.id, it.role) }) }

    /**
     * 경계 막대 보정. 앞 `first`획은 초성, `second`획까지는 중성, 나머지는 종성이다(받침 없는 음절은 `second` = 획 수).
     * 모든 획의 역할을 고정하므로 이후에 쓰는 획만 자동으로 나눈다. 바뀐 획이 없으면 `null`.
     */
    fun setBoundaries(first: Int, second: Int): Command.AssignRoles? {
        if (isStrokeActive) throw CaptureSessionException.StrokeInProgress()
        val sample = current ?: return null
        val n = sample.strokes.size
        require(validBoundaries(first, second, n, currentSample.layout.hasFinal))
        val changed = sample.strokes.mapIndexedNotNull { i, w ->
            val role = roleAt(i, first, second)
            w.takeIf { it.role != role }?.also { it.role = role }
        }
        sample.pinned = n
        sample.margin = Double.POSITIVE_INFINITY
        return reassign(currentSample.sampleId, changed)
    }

    /** 표본의 마지막 획을 되돌리고 남은 획을 다시 나눈다. 되돌릴 획이 없으면 빈 목록. */
    fun undoLast(): List<Command> {
        if (isStrokeActive) throw CaptureSessionException.StrokeInProgress()
        val sample = current ?: return emptyList()
        val last = sample.strokes.removeLastOrNull() ?: return emptyList()
        sample.pinned = minOf(sample.pinned, sample.strokes.size)
        sample.reviewed = false
        val changed = resegment(sample, currentSample.syllable, complete = false)
        return listOfNotNull(Command.UndoStroke(last.id), reassign(currentSample.sampleId, changed))
    }

    /** 현재 표본의 획을 모두 비운다. 반환한 ID의 획을 캔버스에서도 지운다. */
    fun rewriteSample(): Pair<List<Command>, List<String>> {
        if (isStrokeActive) throw CaptureSessionException.StrokeInProgress()
        val removed = written.remove(currentSample.sampleId)?.strokes?.map { it.id }.orEmpty()
        if (removed.isEmpty()) return emptyList<Command>() to removed
        return currentSample.roles.map { Command.RewriteRole(currentSample.sampleId, it) } to removed
    }

    // 전환

    /**
     * 음절을 마칠 때 모든 역할에 획이 있게 다시 나눈다. 역할이 바뀌었거나 결과가 애매하면([needsCheck]) 확인을 요청하며,
     * 호출자는 색을 보여 주고 다음 글자로 넘어가지 않는다. 같은 획으로 다시 부르면 요청하지 않는다.
     * `null`이면 넘어가도 된다. 획이 모자라 나눌 수 없으면 [nextSample]이 빈 역할 확인을 요구한다.
     */
    fun completeSample(): Review? {
        if (isStrokeActive) throw CaptureSessionException.StrokeInProgress()
        val sample = current ?: return null
        if (sample.reviewed) return null
        val changed = resegment(sample, currentSample.syllable, complete = true)
        if (changed.isEmpty() && !needsCheck) return null
        sample.reviewed = true
        return Review(reassign(currentSample.sampleId, changed))
    }

    /**
     * 현재 표본이 아닌 쓴 표본도 마칠 때처럼 다시 나눠 바뀐 역할을 돌려준다. 여러 글자를 받는 고치기에서
     * 「이전 글자」로 옮겨 다니며 쓰면 [completeSample]을 거치지 않은 글자가 생기므로, 다시 만들기 전에 한 번 부른다.
     * 이미 확인을 거친 표본은 건너뛴다.
     */
    fun completeOthers(): List<Command.AssignRoles> {
        if (isStrokeActive) throw CaptureSessionException.StrokeInProgress()
        return samples.filter { it !== currentSample }.mapNotNull { spec ->
            val sample = written[spec.sampleId]?.takeIf { it.strokes.isNotEmpty() && !it.reviewed } ?: return@mapNotNull null
            sample.reviewed = true
            reassign(spec.sampleId, resegment(sample, spec.syllable, complete = true))
        }
    }

    /** 다음 표본. 비어 있는 역할이 있으면 확인을 요구한다. */
    fun nextSample(force: Boolean = false) {
        if (isStrokeActive) throw CaptureSessionException.StrokeInProgress()
        if (sampleIndex + 1 >= samples.size) throw CaptureSessionException.NoMoreSamples()
        if (!force) {
            currentSample.roles.firstOrNull { it !in currentRoles }?.let { throw CaptureSessionException.RoleEmpty(it) }
        }
        sampleIndex += 1
    }

    /** 이전 표본. 잘못 넘긴 글자로 돌아가 되돌리기·다시 쓰기를 할 수 있다. 빈 역할 확인은 하지 않는다. */
    fun previousSample() {
        if (isStrokeActive) throw CaptureSessionException.StrokeInProgress()
        if (sampleIndex == 0) throw CaptureSessionException.NoMoreSamples()
        sampleIndex -= 1
    }
}

/**
 * 경계 막대가 놓일 수 있는 자리. 초성은 비지 않고 손잡이는 서로 넘지 않는다. 쓰는 중이라 뒤 역할이 비는 것만 허용하므로
 * 두 손잡이는 끝(`n`)에서만 겹친다. 받침 없는 음절은 두 번째 손잡이가 늘 끝이다.
 */
fun validBoundaries(first: Int, second: Int, n: Int, hasFinal: Boolean): Boolean =
    first in 1..second && second <= n && (first < second || second == n) && (hasFinal || second == n)

/** 역할이 획 순서대로 초·중·종성으로 이어지는지(`[초성][중성][종성]`). */
fun inOrder(roles: List<Role>): Boolean = roles.zipWithNext().all { (a, b) -> a <= b }

/**
 * 역할을 경계 막대의 경계로 나타낼 수 있는지. 순서가 섞였거나([inOrder]) 중간 역할이 빈(`[초성][종성]`) 표본은
 * 단계 입력으로 복원한 것이라 [validBoundaries]를 지키는 경계가 없다. 획이 없으면 나타낼 것이 없어 맞는다고 본다.
 */
fun fitsBar(roles: List<Role>, hasFinal: Boolean): Boolean {
    if (roles.isEmpty()) return true
    val first = roles.count { it == Role.L }
    return inOrder(roles) && validBoundaries(first, first + roles.count { it == Role.V }, roles.size, hasFinal)
}

/**
 * 경계 막대에서 칸 폭 단위 위치 `x`를 눌렀을 때 잡는 손잡이(1: 초성|중성, 2: 중성|종성). 가장 가까운 손잡이도
 * `reach`(칸 폭 단위)보다 멀면 0이다. 두 손잡이가 끝에서 겹치면 뒤 손잡이는 움직일 수 없으므로 앞 손잡이를 잡는다.
 * 받침 없는 음절은 앞 손잡이뿐이다.
 */
fun grabHandle(x: Double, reach: Double, first: Int, second: Int, hasFinal: Boolean): Int {
    val toFirst = abs(x - first)
    val toSecond = if (hasFinal && second > first) abs(x - second) else Double.POSITIVE_INFINITY
    return when {
        minOf(toFirst, toSecond) > reach -> 0
        toSecond < toFirst -> 2
        else -> 1
    }
}

/**
 * 경계 막대에서 `handle`(1: 초성|중성, 2: 중성|종성) 손잡이를 칸 경계 `at`으로 끈 결과. 늘 [validBoundaries]를 지킨다.
 * 받침 없는 음절은 두 번째 손잡이가 없다(`second == n`).
 */
fun dragBoundary(handle: Int, at: Int, first: Int, second: Int, n: Int): Pair<Int, Int> = when (handle) {
    1 -> at.coerceIn(1, if (second == n) n else second - 1) to second
    2 -> first to at.coerceIn(minOf(first + 1, n), n)
    else -> first to second
}

/** 경계 `first`·`second`로 나눴을 때 `i`번째 획의 역할. */
fun roleAt(i: Int, first: Int, second: Int): Role = if (i < first) Role.L else if (i < second) Role.V else Role.T

/** 흐린 안내 글자. 한 번 입력의 역할 구역(Rust `font_core::guide`)은 화면에 그리지 않고 자동 나누기의 기준으로만 쓴다. */
object RoleGuide {
    /** 흐린 안내 글자와 구역 표가 있는 음절인지. 없으면 안내 글자를 그리지 않는다(안내 글꼴에도 없다). */
    fun hasGhost(sample: SampleSpec): Boolean = guideRegions(sample.syllable, Role.L) != null
}
