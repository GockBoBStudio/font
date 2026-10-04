package app.songeulkkol.capture

/** 앱이 어느 단계에서 종료돼도 하던 것을 이어 하려고 저장소에 적어 두는 단계(`StoreHandle.setProgress`). */
enum class Stage(val code: String) {
    /** 36자를 쓰는 중이거나 아직 만들지 않았다. 저장할 것이 없다. */
    WRITING("writing"),

    /** AI가 만드는 중. 앱이 종료되면 생성은 모델부터 다시 돈다. */
    GENERATING("generating"),

    /** 검수 화면. 고른 조각을 함께 저장한다. */
    REVIEW("review"),

    /** 검수에서 고른 조각의 출처 글자를 다시 쓰는 중. */
    FIXING("fixing"),

    /** 다 쓰고 조합을 다시 하는 중. 조합은 다시 해도 같은 결과라 이어 하면 된다. */
    FINISHING("finishing"),

    /** 폰트를 만들었고 미리보기·내보내기 단계다. */
    DONE("done");

    companion object {
        fun of(code: String) = entries.firstOrNull { it.code == code } ?: WRITING
    }
}

/** 다시 쓰기 세션: 글자 목록과 글자마다의 표본 ID(이미 쓴 획을 이어받으려고 같은 ID로 복원한다). */
data class FixPlan(val characters: String, val sampleIds: List<String>, val groupLabel: String)

/**
 * 저장하는 진행 상태. 두 앱이 같은 한 줄 형식을 쓴다: `v1`, 단계, 광고 보상 여부(0/1), 고른 조각 번호(쉼표),
 * 다시 쓰기 라벨, 글자, 표본 ID(쉼표)를 탭으로 잇는다. 알아볼 수 없으면 아무것도 하지 않던 상태로 본다.
 */
data class Progress(
    val stage: Stage = Stage.WRITING,
    /** 보상형 광고를 끝까지 봤다. 이어서 만들 때 광고 없이 바로 생성한다. */
    val adEarned: Boolean = false,
    /** 검수에서 고른 조각의 슬롯 번호(`slotIdsOf`). */
    val selected: List<Int> = emptyList(),
    val fix: FixPlan? = null,
    /** 고른 조각을 저장한 적이 있다. 모두 해제한 빈 선택도 저장한 것이라, 이어 열 때 처음 상태(만들지 못한 글자 표시)로 되돌리지 않는다. */
    val touched: Boolean = selected.isNotEmpty(),
) {
    fun encode(): String = listOf(
        "v1",
        stage.code,
        if (adEarned) "1" else "0",
        if (selected.isNotEmpty()) selected.joinToString(",") else if (touched) "-" else "",
        fix?.groupLabel.orEmpty(),
        fix?.characters.orEmpty(),
        fix?.sampleIds?.joinToString(",").orEmpty(),
    ).joinToString("\t")

    companion object {
        fun decode(text: String?): Progress {
            val f = text?.split("\t") ?: return Progress()
            if (f.size != 7 || f[0] != "v1") return Progress()
            val ids = f[6].split(",").filter { it.isNotEmpty() }
            val fix = if (f[5].isNotEmpty() && ids.size == f[5].length) FixPlan(f[5], ids, f[4]) else null
            return Progress(
                stage = Stage.of(f[1]),
                adEarned = f[2] == "1",
                selected = f[3].split(",").mapNotNull { it.toIntOrNull() },
                fix = fix,
                touched = f[3].isNotEmpty(),
            )
        }
    }
}
