package app.songeulkkol.capture

import java.util.UUID
import uniffi.ink_contract.Command
import uniffi.ink_contract.Role
import uniffi.ink_contract.SyllableLayout
import uniffi.ink_contract.VowelLayout
import uniffi.mobile_bridge.ResumeState
import uniffi.mobile_bridge.decompose
import uniffi.mobile_bridge.experimentGroup
import uniffi.mobile_bridge.guideRegions
import uniffi.mobile_bridge.sampleGroups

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
    /** 진행 표시용 표본 그룹 이름. 예: `A`, `E·보완`. 그룹 없이 만든 표본은 `null`. */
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

        /** 작성 표본 목록. Rust `sample_groups`(A–D 기본, E–G 받침 보완)의 순서 그대로다. iOS와 같다. */
        val standard: List<SampleSpec> by lazy {
            sampleGroups().flatMap { g -> g.syllables.map { of(Char(it.toInt()), g.label)!! } }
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

/** 펜 다운 시점에 고정하는 획 문맥. 획 진행 중 역할이 바뀌어도 이 값으로 변환한다. */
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
    /** 획을 쓰는 중에는 역할·표본을 바꾸지 않는다. */
    class StrokeInProgress : CaptureSessionException()

    /** 현재 역할에 획이 없다. 사용자 확인 후 `force = true`로 다시 호출한다. */
    class RoleEmpty(val role: Role) : CaptureSessionException()

    class NoMoreRoles : CaptureSessionException()

    class NoMoreSamples : CaptureSessionException()
}

/** 표본·역할 전환과 공통 명령 생성을 담당하는 UI 없는 상태 기계. 메인 스레드에서만 쓴다(iOS `CaptureSession`과 같다). */
class CaptureSession(val samples: List<SampleSpec>) {
    private data class RoleKey(val sampleId: String, val role: Role)

    init {
        require(samples.isNotEmpty())
    }

    var sampleIndex = 0
        private set
    var roleIndex = 0
        private set

    /** 펜 다운 때 고정한 문맥. 도구 사용이 끝나면 비운다. */
    private var pendingContext: StrokeContext? = null
    val isStrokeActive: Boolean get() = pendingContext != null
    private var nextOrder = mutableMapOf<String, UInt>()
    private var activeStrokes = mutableMapOf<RoleKey, MutableList<String>>()

    /**
     * 저장소의 이어 쓰기 상태로 순서 번호와 역할별 획 목록을 복원하고, 첫 미완료 표본의 첫 빈 역할로 이동한다.
     * 순서 번호는 저장소가 실행 취소된 획까지 포함해 계산하므로 다시 쓰이지 않는다.
     */
    fun restore(state: ResumeState) {
        nextOrder = state.nextOrder.associate { it.sampleId to it.next }.toMutableMap()
        activeStrokes = mutableMapOf()
        for (s in state.active) {
            activeStrokes.getOrPut(RoleKey(s.sampleId, s.role)) { mutableListOf() }.add(s.strokeId)
        }
        pendingContext = null
        val firstIncomplete = samples.indexOfFirst { sample ->
            sample.roles.any { activeStrokes[RoleKey(sample.sampleId, it)] == null }
        }
        sampleIndex = if (firstIncomplete >= 0) firstIncomplete else samples.size - 1
        roleIndex = currentSample.roles.indexOfFirst { strokeIds(it).isEmpty() }.coerceAtLeast(0)
    }

    val currentSample: SampleSpec get() = samples[sampleIndex]
    val currentRole: Role get() = currentSample.roles[roleIndex]
    val isLastRole: Boolean get() = roleIndex == currentSample.roles.size - 1

    fun strokeIds(role: Role): List<String> = activeStrokes[RoleKey(currentSample.sampleId, role)].orEmpty()

    // 획

    /** 펜 다운. 역할·표본·음절 칸을 이 시점에 고정해 돌려준다. */
    fun beginStroke(cellRect: CellRect, toolWidth: Double): StrokeContext {
        val s = currentSample
        return StrokeContext(s.sampleId, currentRole, s.syllable, s.layout, cellRect, toolWidth)
            .also { pendingContext = it }
    }

    /** 도구 사용 종료. 확정되지 않은(취소된) 획의 문맥은 버린다. */
    fun endStroke() {
        pendingContext = null
    }

    /** 확정 획을 기록하고 저장할 명령을 만든다. 획 ID·순서는 앱이 부여한다. */
    fun commit(context: StrokeContext, convert: (strokeId: String, order: UInt) -> uniffi.ink_contract.Stroke): Command.CommitStroke {
        val order = nextOrder[context.sampleId] ?: 0u
        nextOrder[context.sampleId] = order + 1u
        val strokeId = "${context.sampleId}-${UUID.randomUUID()}"
        activeStrokes.getOrPut(RoleKey(context.sampleId, context.role)) { mutableListOf() }.add(strokeId)
        return Command.CommitStroke(convert(strokeId, order))
    }

    /** 현재 역할의 마지막 획을 되돌린다. 없으면 `null`. */
    fun undoLast(): Command.UndoStroke? {
        if (isStrokeActive) throw CaptureSessionException.StrokeInProgress()
        val id = activeStrokes[RoleKey(currentSample.sampleId, currentRole)]?.removeLastOrNull() ?: return null
        return Command.UndoStroke(id)
    }

    /** 현재 역할의 획을 모두 비운다. 반환한 ID의 획을 캔버스에서도 지운다. */
    fun rewriteRole(): Pair<Command.RewriteRole, List<String>> {
        if (isStrokeActive) throw CaptureSessionException.StrokeInProgress()
        val key = RoleKey(currentSample.sampleId, currentRole)
        val removed = activeStrokes.remove(key).orEmpty()
        return Command.RewriteRole(key.sampleId, key.role) to removed
    }

    // 전환

    fun nextRole(force: Boolean = false) {
        if (isStrokeActive) throw CaptureSessionException.StrokeInProgress()
        if (isLastRole) throw CaptureSessionException.NoMoreRoles()
        if (!force && strokeIds(currentRole).isEmpty()) throw CaptureSessionException.RoleEmpty(currentRole)
        roleIndex += 1
    }

    fun previousRole() {
        if (isStrokeActive) throw CaptureSessionException.StrokeInProgress()
        if (roleIndex == 0) throw CaptureSessionException.NoMoreRoles()
        roleIndex -= 1
    }

    /** 다음 표본. 비어 있는 역할이 있으면 확인을 요구한다. */
    fun nextSample(force: Boolean = false) {
        if (isStrokeActive) throw CaptureSessionException.StrokeInProgress()
        if (sampleIndex + 1 >= samples.size) throw CaptureSessionException.NoMoreSamples()
        if (!force) {
            currentSample.roles.firstOrNull { strokeIds(it).isEmpty() }?.let { throw CaptureSessionException.RoleEmpty(it) }
        }
        sampleIndex += 1
        roleIndex = 0
    }
}

/**
 * 작성 화면의 역할 안내 영역(음절 칸 [0,1]², y 아래). 입력 안내용이며 획을 자르는 마스크가 아니다.
 * 흐린 안내 글자에 맞춰 칸을 초·중·종성으로 나눈 구역(Rust `font_core::guide`)이며, 표에 없는 음절은 배치 템플릿으로 대신한다.
 */
object RoleGuide {
    /** 흐린 안내 글자와 구역 표가 있는 음절인지. 없으면 안내 글자를 그리지 않는다(안내 글꼴에도 없다). */
    fun hasGhost(sample: SampleSpec): Boolean = guideRegions(sample.syllable, Role.L) != null

    fun regions(role: Role, sample: SampleSpec): List<CellRect> =
        guideRegions(sample.syllable, role)?.map { CellRect(it.x0, it.y0, it.x1 - it.x0, it.y1 - it.y0) }
            ?: listOf(template(role, sample.layout))

    /** 배치 템플릿. iOS `RoleGuide`와 같은 비율. */
    fun template(role: Role, layout: SyllableLayout): CellRect {
        val top = if (layout.hasFinal) 0.6 else 1.0
        return when {
            role == Role.T -> CellRect(0.0, 0.6, 1.0, 0.4)
            layout.vowel == VowelLayout.VERTICAL && role == Role.L -> CellRect(0.0, 0.0, 0.55, top)
            layout.vowel == VowelLayout.VERTICAL -> CellRect(0.55, 0.0, 0.45, top)
            layout.vowel == VowelLayout.HORIZONTAL && role == Role.L -> CellRect(0.0, 0.0, 1.0, top * 0.55)
            layout.vowel == VowelLayout.HORIZONTAL -> CellRect(0.0, top * 0.55, 1.0, top * 0.45)
            role == Role.L -> CellRect(0.0, 0.0, 0.6, top * 0.55)
            // ㅘ처럼 오른쪽과 아래를 둘러싸므로 칸 전체(받침 영역 제외)를 가리킨다.
            else -> CellRect(0.0, 0.0, 1.0, top)
        }
    }
}
