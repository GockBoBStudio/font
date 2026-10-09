package app.songeulkkol.capture

/**
 * 펜 다운부터 Ink 확정 콜백까지의 획. 메인 스레드 전용이며 키는 Ink의 `InProgressStrokeId`다(테스트에서는 아무 값).
 *
 * 저장 원천은 Ink가 넘기는 확정 입력이다. 다만 펜을 뗀 뒤 확정 콜백 전에 화면이 멈추거나 닫히면 획을 잃으므로,
 * 입력 경로에서 받은 점을 함께 모아 두었다가 그때만 이 점으로 먼저 저장한다(`commitLifted`). 뒤늦게 온 Ink 획은
 * 다시 저장하지 않고 그리기만 한다.
 */
class PendingStrokes<K> {
    /** Ink 확정 획을 받았을 때 할 일. */
    sealed interface Finished {
        /** 아직 저장하지 않았다. 이 문맥으로 커밋한다. */
        class Commit(val context: StrokeContext) : Finished

        /** 이미 모은 점으로 저장했다. 이 ID로 화면에만 옮긴다. */
        class DrawOnly(val strokeId: String) : Finished
    }

    private class Entry(val context: StrokeContext) {
        val points = mutableListOf<InputPoint>()
        var lifted = false
        var committedId: String? = null
    }

    // 넣은 순서 = 펜 다운 순서. 먼저 저장할 때 이 순서로 순서 번호를 받는다.
    private val entries = LinkedHashMap<K, Entry>()

    val isEmpty: Boolean get() = entries.isEmpty()

    fun begin(key: K, context: StrokeContext) {
        entries[key] = Entry(context)
    }

    /** 펜을 뗀 뒤의 점은 받지 않는다. */
    fun append(key: K, point: InputPoint) {
        entries[key]?.takeIf { !it.lifted }?.points?.add(point)
    }

    /** 펜 업. 이제 Ink 확정을 기다린다. */
    fun lift(key: K) {
        entries[key]?.lifted = true
    }

    /** 취소된 획은 확정되지 않으므로 문맥과 점을 버린다. */
    fun cancel(key: K) {
        entries.remove(key)
    }

    /** 추적 로그용: 이 키의 획을 아직 기다리고 있는가. */
    fun contains(key: K): Boolean = key in entries

    /**
     * 펜을 뗐는데 Ink 확정이 끝내 오지 않는 획을 버리고 그 키를 돌려준다. 먼저 `commitLifted`로 저장해 둔 뒤 부른다.
     * 이래야 확정을 기다리느라 입력이 영영 막히지 않는다. 뒤늦게 온 Ink 획은 모르는 획이라 무시된다(그림은 저장소에서 다시 그린다).
     */
    fun dropLifted(): List<K> {
        val keys = entries.filterValues { it.lifted }.keys.toList()
        keys.forEach(entries::remove)
        return keys
    }

    /** Ink 확정 콜백. 모르는 획(이미 취소됨)이면 `null`. */
    fun takeForInk(key: K): Finished? {
        val entry = entries.remove(key) ?: return null
        return entry.committedId?.let { Finished.DrawOnly(it) } ?: Finished.Commit(entry.context)
    }

    /**
     * 펜을 뗐지만 아직 저장하지 않은 획을 펜 다운 순서대로 `commit`에 넘기고, 돌려받은 획 ID를 기록한다.
     * 펜이 닿아 있는 획은 건드리지 않는다.
     */
    fun commitLifted(commit: (StrokeContext, List<InputPoint>) -> String) {
        for (entry in entries.values) {
            if (entry.lifted && entry.committedId == null) entry.committedId = commit(entry.context, entry.points.toList())
        }
    }
}
