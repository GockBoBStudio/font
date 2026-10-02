//! 컴포넌트 슬롯과 입력 표본 목록. `scripts/build_sample_list.py`의 포팅이며,
//! `fixtures/jamo/`의 골든 데이터로 동일성을 검증한다.

use std::{
    collections::{BTreeMap, BTreeSet},
    fmt,
};

use ink_contract::VowelLayout;

use crate::jamo::{
    compound_final_parts, initial_vowel_group, vowel_layout, InitialGroup, Syllable, INITIAL_VOWEL_GROUPS,
    INITIAL_VOWEL_GROUP_COUNT, INITIAL_VOWEL_GROUP_NAMES, L_CHARS, L_COUNT, T_CHARS, T_COUNT, V_CHARS,
};

/// 폰트 생성에 필요한 위치별 자모 조건.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum Slot {
    Initial {
        l: u8,
        group: InitialGroup,
    },
    Medial {
        v: u8,
        has_final: bool,
    },
    /// `layout`이 `None`이면 배치와 무관하게 공유하는 축소 모델.
    Final {
        t: u8,
        layout: Option<VowelLayout>,
    },
}

/// 사용자 안내·보고서용 표기. 예: `초성 ㄱ(세로·받침)`, `중성 ㅏ(받침 없음)`, `종성 ㄱ(세로)`.
impl fmt::Display for Slot {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let finals = |has: bool| if has { "받침" } else { "받침 없음" };
        match *self {
            Slot::Initial { l, group } => {
                let vowels = INITIAL_VOWEL_GROUP_NAMES[group.vowel_group as usize];
                write!(f, "초성 {}({vowels}·{})", L_CHARS[l as usize], finals(group.has_final))
            }
            Slot::Medial { v, has_final } => write!(f, "중성 {}({})", V_CHARS[v as usize], finals(has_final)),
            Slot::Final { t, layout } => {
                write!(f, "종성 {}", T_CHARS[t as usize].unwrap_or('?'))?;
                match layout {
                    None => Ok(()),
                    Some(VowelLayout::Vertical) => f.write_str("(세로)"),
                    Some(VowelLayout::Horizontal) => f.write_str("(가로)"),
                    Some(VowelLayout::Mixed) => f.write_str("(섞임)"),
                }
            }
        }
    }
}

/// 종성을 배치별로 구분할지 여부.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FinalModel {
    /// 현행 설계: 종성 27종 × 배치 3종.
    PerLayout,
    /// 축소 실험: 종성 27종을 배치와 무관하게 재사용.
    Shared,
}

/// 음절 하나가 제공하는 슬롯.
pub fn slots(s: Syllable, model: FinalModel) -> Vec<Slot> {
    let mut out =
        vec![Slot::Initial { l: s.l, group: InitialGroup::of(s) }, Slot::Medial { v: s.v, has_final: s.has_final() }];
    if s.has_final() {
        let layout = match model {
            FinalModel::PerLayout => Some(vowel_layout(s.v)),
            FinalModel::Shared => None,
        };
        out.push(Slot::Final { t: s.t, layout });
    }
    out
}

/// 전체 11,172자가 요구하는 슬롯 집합.
pub fn universe(model: FinalModel) -> BTreeSet<Slot> {
    Syllable::all().flat_map(|s| slots(s, model)).collect()
}

pub fn covered(samples: &[Syllable], model: FinalModel) -> BTreeSet<Slot> {
    samples.iter().flat_map(|&s| slots(s, model)).collect()
}

/// `target`을 다시 쓰면 슬롯 원본이 바뀌어 함께 달라지는 다른 음절(코드 포인트 순). 슬롯을 하나라도 공유하는 음절이다.
pub fn affected(target: Syllable, model: FinalModel) -> Vec<Syllable> {
    let mine = slots(target, model);
    Syllable::all().filter(|&s| s != target && slots(s, model).iter().any(|slot| mine.contains(slot))).collect()
}

/// 직접 표본이 없는 슬롯을 채우는 규칙 경로(JAMO_PIPELINE §6: 직접 표본 → 검증된 규칙 → 추가 작성).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SlotPath {
    /// 같은 종성의 다른 배치 표본을 그대로 쓴다.
    Reuse(Slot),
    /// 겹받침을 같은 배치의 홑받침 두 개(앞, 뒤)로 합성한다.
    Compound(Slot, Slot),
}

/// 직접 표본이 없을 때 시도할 경로를 우선순위 순으로 돌려준다.
/// 초성·중성은 없다(그룹 간 재사용·복합모음 합성은 별도 검증). 종성은 다른 배치 재사용 → 겹받침 합성.
pub fn fallbacks(slot: Slot) -> Vec<SlotPath> {
    let Slot::Final { t, layout } = slot else { return Vec::new() };
    let mut out = Vec::new();
    if let Some(layout) = layout {
        // 잠정: 섞임을 세로·가로 양쪽과 닮았다고 보고 먼저, 섞임 자신은 받침 자리가 아래 전폭인 가로를 먼저 시도한다.
        let others = [VowelLayout::Mixed, VowelLayout::Horizontal, VowelLayout::Vertical];
        out.extend(
            others.into_iter().filter(|&l| l != layout).map(|l| SlotPath::Reuse(Slot::Final { t, layout: Some(l) })),
        );
    }
    if let Some((a, b)) = compound_final_parts(t) {
        out.push(SlotPath::Compound(Slot::Final { t: a, layout }, Slot::Final { t: b, layout }));
    }
    out
}

/// 직접 표본이 없는 슬롯에 쓸 규칙. 기본(`Default`)은 모두 꺼짐이고, 앱의 조합 경로는 `ALL`을 쓴다.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Rules {
    /// 종성을 다른 모음 배치의 같은 종성 표본으로 채운다(`SlotPath::Reuse`).
    pub reuse_final: bool,
    /// 겹받침을 같은 배치의 홑받침 두 개로 합성한다(`SlotPath::Compound`).
    pub compound_final: bool,
}

impl Rules {
    pub const NONE: Self = Self { reuse_final: false, compound_final: false };
    pub const ALL: Self = Self { reuse_final: true, compound_final: true };
}

/// 직접 표본이 없는 슬롯을 켜진 규칙의 경로로 채운다. 재사용은 직접 표본만, 합성은 직접·재사용 슬롯을 재료로 쓴다.
/// 경로 순서(`fallbacks`)대로 시도하므로 재사용할 수 있으면 합성하지 않는다. `direct`에 있는 슬롯은 덮지 않는다.
pub fn derive(direct: &BTreeSet<Slot>, model: FinalModel, rules: Rules) -> BTreeMap<Slot, SlotPath> {
    if rules == Rules::NONE {
        return BTreeMap::new();
    }
    let reuse = |p: &SlotPath| matches!(p, SlotPath::Reuse(from) if rules.reuse_final && direct.contains(from));
    let available = |s: &Slot| direct.contains(s) || fallbacks(*s).iter().any(reuse);
    universe(model)
        .into_iter()
        .filter(|s| !direct.contains(s))
        .filter_map(|slot| {
            let path = fallbacks(slot).into_iter().find(|p| match p {
                SlotPath::Reuse(_) => reuse(p),
                SlotPath::Compound(a, b) => rules.compound_final && available(a) && available(b),
            })?;
            Some((slot, path))
        })
        .collect()
}

/// 입력 표본 묶음(A–L 기본, M 받침 보완).
#[derive(Debug, Clone)]
pub struct SampleGroup {
    pub id: char,
    pub syllables: Vec<Syllable>,
    /// 세로 배치 받침 보완 그룹(M). 기본 12칸(A–L)만으로는 세로 배치의 일부 종성 슬롯이 비어 전체 음절을 만들 수 없다.
    pub supplementary: bool,
}

fn l_index(c: char) -> u8 {
    L_CHARS.iter().position(|&x| x == c).unwrap() as u8
}

fn v_indices(chars: &str) -> Vec<u8> {
    chars.chars().map(|c| V_CHARS.iter().position(|&x| x == c).unwrap() as u8).collect()
}

/// 규칙 기반 입력 표본 목록(`scripts/build_sample_list.py`가 같은 규칙으로 만든 오라클이 있다). 초성 모음 묶음 6개 ×
/// 받침 유무 12칸(A–L, 228자)은 칸마다 초성 19종을 한 번씩 받고 모음은 묶음 안에서 순환한다. 받침 있는 칸의 종성은
/// 칸 번호만큼 밀어 배정하고, 모음은 받침 있는 칸에서 2칸 밀어 시작한다(3이면 안내 글꼴 구역 표가 쥫에서 나뉘지 않는다). 그래도 빠진 (종성, 모음 배치)는 배치별 보완 그룹(M부터, 비면 생략)이 채운다.
pub fn sample_groups() -> Vec<SampleGroup> {
    let order: Vec<u8> = "ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎㄲㄸㅃㅆㅉ".chars().map(l_index).collect();
    let syl = |l: u8, v: u8, t: usize| Syllable::new(l, v, t as u8).unwrap();

    let mut groups = Vec::new();
    for has_final in [false, true] {
        for (k, members) in INITIAL_VOWEL_GROUPS.iter().enumerate() {
            let vowels = v_indices(members);
            let shift = if has_final { 2 } else { 0 };
            groups.push(SampleGroup {
                id: (b'A' + groups.len() as u8) as char,
                syllables: order
                    .iter()
                    .enumerate()
                    .map(|(i, &l)| {
                        let t = if has_final { (i + 9 * k) % 27 + 1 } else { 0 };
                        syl(l, vowels[(i + shift) % vowels.len()], t)
                    })
                    .collect(),
                supplementary: false,
            });
        }
    }
    let base: Vec<Syllable> = groups.iter().flat_map(|g| g.syllables.clone()).collect();
    let vert = v_indices("ㅏㅑㅓㅕㅣㅐㅔㅒㅖ");
    let horiz = v_indices("ㅗㅛㅜㅠㅡ");
    let mix = v_indices("ㅘㅙㅚㅝㅞㅟㅢ");
    for (kind, vowels) in
        [(VowelLayout::Vertical, &vert), (VowelLayout::Horizontal, &horiz), (VowelLayout::Mixed, &mix)]
    {
        let used: BTreeSet<u8> =
            base.iter().filter(|s| s.has_final() && vowel_layout(s.v) == kind).map(|s| s.t).collect();
        let syllables: Vec<Syllable> = (1..T_COUNT)
            .filter(|t| !used.contains(t))
            .enumerate()
            .map(|(i, t)| syl(order[(i + 5) % L_COUNT as usize], vowels[i % vowels.len()], t as usize))
            .collect();
        if !syllables.is_empty() {
            groups.push(SampleGroup { id: (b'A' + groups.len() as u8) as char, syllables, supplementary: true });
        }
    }
    groups
}

/// 손글씨 실험에서 초성을 칸끼리 비교할 초성(JAMO_PIPELINE 「손글씨 실험 절차」).
pub const EXPERIMENT_INITIALS: [char; 2] = ['ㄱ', 'ㅅ'];

/// 종성을 같은 갈래끼리 비교할 섞임 배치(ㅘ형)의 두 갈래: 폰트 정확 층 측정에서 이 배치만 안쪽 오차가 컸다(FINDINGS 「종성 재측정」).
pub const MIXED_FINAL_BRANCHES: [&str; 2] = ["ㅘㅙㅚㅢ", "ㅝㅞㅟ"];

/// 손글씨 실험용 추가 음절. 초성 6그룹의 재사용 오차를 재려면 같은 칸(초성 × 모음 묶음 × 받침 유무)에 표본이 둘 있어야
/// 기준선이 생기는데, 표준 목록은 칸마다 하나뿐이다. `EXPERIMENT_INITIALS`의 칸마다 표준에 없는 같은 묶음의 모음으로
/// 하나를 더한다(받침 칸은 종성 ㄴ). ㅡ 묶음은 모음이 하나뿐이라 받침 없는 칸은 칸 안 쌍이 없어 더하지 않는다.
///
/// 종성은 섞임 배치의 두 갈래(`MIXED_FINAL_BRANCHES`)가 따로인지 보려고, 종성 ㄱ·ㄴ마다 갈래당 표본이 둘 이상 되게
/// 초성 ㄱ 음절을 더한다. 이미 있는 음절은 뺀다.
pub fn experiment_samples() -> Vec<Syllable> {
    let standard: Vec<Syllable> = sample_groups().into_iter().flat_map(|g| g.syllables).collect();
    let mut all = standard;
    let standard_len = all.len();
    let t_n = T_CHARS.iter().position(|&c| c == Some('ㄴ')).unwrap() as u8;

    for l in EXPERIMENT_INITIALS.map(l_index) {
        for group in 0..INITIAL_VOWEL_GROUP_COUNT {
            for fin in [false, true] {
                if INITIAL_VOWEL_GROUPS[group as usize].chars().count() == 1 && !fin {
                    continue;
                }
                let in_cell = |s: &&Syllable| s.l == l && initial_vowel_group(s.v) == group && s.has_final() == fin;
                let cell: Vec<Syllable> = all.iter().filter(in_cell).copied().collect();
                if cell.len() >= 2 {
                    continue;
                }
                let t = if fin { t_n } else { 0 };
                let vowels = v_indices(INITIAL_VOWEL_GROUPS[group as usize]);
                // 칸에 이미 있는 모음과 다른 모음을 먼저 쓴다.
                let (fresh, same): (Vec<u8>, Vec<u8>) =
                    vowels.into_iter().partition(|v| cell.iter().all(|s| s.v != *v));
                if let Some(s) =
                    fresh.into_iter().chain(same).filter_map(|v| Syllable::new(l, v, t)).find(|s| !all.contains(s))
                {
                    all.push(s);
                }
            }
        }
    }

    let l = l_index('ㄱ');
    for t_char in ['ㄱ', 'ㄴ'] {
        let t = T_CHARS.iter().position(|&c| c == Some(t_char)).unwrap() as u8;
        for branch in MIXED_FINAL_BRANCHES {
            let vowels = v_indices(branch);
            let have = |all: &[Syllable]| all.iter().filter(|s| s.t == t && vowels.contains(&s.v)).count();
            for &v in &vowels {
                if have(&all) >= 2 {
                    break;
                }
                if let Some(s) = Syllable::new(l, v, t).filter(|s| !all.contains(s)) {
                    all.push(s);
                }
            }
        }
    }
    all.split_off(standard_len)
}

/// AI 생성(공개 DM-Font)의 참고 글자. `ml/splits/chars.json`의 `ref`와 같다(공개 36자에서 `훟`→`뭏`, ML_PLAN
/// 「앱 먼저」). 초성 19·중성 21·종성 28(없음 포함)을 모두 덮어야 KS X 1001 2,350자를 전부 만들 수 있다.
pub const AI_REFERENCES: &str = "값같곬곶깎넋늪닫닭닻됩뗌략몃밟볘뺐뽈솩쐐앉않얘얾엌옳읊죡쮜춰츄퀭틔핀핥뭏";

pub fn ai_reference_samples() -> Vec<Syllable> {
    AI_REFERENCES.chars().map(|c| Syllable::decompose(c as u32).unwrap()).collect()
}

/// 작성 화면이 안내할 수 있는 모든 음절(표준 + 실험 + AI 참고 목록 + 그 36자로 정한 AI 생성·검수 글자, 중복 제외). 안내 글꼴과
/// 역할 영역 표(`guide`)가 이 집합을 덮는다. AI 생성 음절은 검수에서 잘못이라고 고르면 다시 쓸 글자가 되고, 검수 글자는
/// 출처를 모를 때 자신을 다시 쓴다.
pub fn guide_syllables() -> Vec<Syllable> {
    let refs = ai_reference_samples();
    let plan = generation_plan(&covered(&refs, FinalModel::PerLayout), &refs);
    let review = review_plan(&plan, &refs);
    let mut seen = BTreeSet::new();
    sample_groups()
        .into_iter()
        .flat_map(|g| g.syllables)
        .chain(experiment_samples())
        .chain(refs.iter().copied())
        .chain(plan.syllables.iter().copied())
        .chain(review)
        .filter(|s| seen.insert(s.codepoint()))
        .collect()
}

/// 빈 슬롯을 채우려고 더 쓸 표본 하나와 그 이유.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SupplementRequest {
    pub syllable: Syllable,
    /// 표본 목록의 그룹(A–M).
    pub group: char,
    /// 받침 보완 그룹(M)의 표본인지.
    pub supplementary: bool,
    /// 이 표본이 채우는 빈 슬롯. 사용자에게 보여 줄 이유다.
    pub slots: Vec<Slot>,
}

/// 빈 슬롯을 표본 목록 순서대로 처음 채우는 음절에 배정한다. A–M이 모든 슬롯을 덮으므로 빈 슬롯은 모두 요청이 된다.
/// 역할을 건너뛴 표본은 그 슬롯이 비어 있으므로 다시 요청된다.
pub fn supplement_requests(mut left: BTreeSet<Slot>, model: FinalModel) -> Vec<SupplementRequest> {
    let mut out = Vec::new();
    for group in sample_groups() {
        for syllable in group.syllables {
            let slots: Vec<Slot> = slots(syllable, model).into_iter().filter(|s| left.remove(s)).collect();
            if !slots.is_empty() {
                out.push(SupplementRequest { syllable, group: group.id, supplementary: group.supplementary, slots });
            }
        }
    }
    debug_assert!(left.is_empty(), "표본 목록이 덮지 못하는 빈 슬롯: {left:?}");
    out
}

/// 빠진 슬롯을 덮으려고 AI로 만들 음절과, 슬롯마다 그 음절 중 누가 후보인지.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct CandidatePlan {
    /// 만들 음절(뽑은 순서).
    pub syllables: Vec<Syllable>,
    /// 슬롯별 후보(뽑은 순서). 빠진 슬롯을 모두 담는다.
    pub per_slot: BTreeMap<Slot, Vec<Syllable>>,
    /// 후보가 `per_slot`개에 못 미친 슬롯(풀에 그 슬롯을 가진 음절이 모자란다).
    pub short: Vec<Slot>,
}

/// 빠진 슬롯마다 후보를 `per_slot`개씩 갖도록 만들 음절을 탐욕으로 뽑는다.
///
/// `pools`는 우선순위 순이다. 앞 풀에서 더는 늘릴 수 없을 때만 다음 풀로 넘어간다(예: KS X 1001 → 11,172자).
/// 매번 아직 후보가 모자란 슬롯을 가장 많이 채우는 음절을 고르고, 동률은 풀 안 순서가 앞선 쪽이다(결정적).
pub fn candidate_plan(
    missing: &BTreeSet<Slot>,
    per_slot: usize,
    pools: &[Vec<Syllable>],
    model: FinalModel,
) -> CandidatePlan {
    // 슬롯을 번호로 바꿔 두고 음절마다 슬롯을 한 번만 구한다(뽑을 때마다 11,172자를 다시 분해하거나 지도를 찾지 않게).
    let order: Vec<Slot> = missing.iter().copied().collect();
    let index: BTreeMap<Slot, usize> = order.iter().enumerate().map(|(i, &s)| (s, i)).collect();
    let mut need = vec![per_slot; order.len()];
    let mut by_slot: Vec<Vec<Syllable>> = vec![Vec::new(); order.len()];
    let mut plan = CandidatePlan::default();
    let mut chosen = BTreeSet::new();
    for pool in pools {
        let listed: Vec<(Syllable, Vec<usize>)> =
            pool.iter().map(|&s| (s, slots(s, model).iter().filter_map(|x| index.get(x).copied()).collect())).collect();
        let mut taken = vec![false; listed.len()];
        for (i, (s, _)) in listed.iter().enumerate() {
            taken[i] = chosen.contains(&s.codepoint());
        }
        loop {
            let mut best: Option<(usize, usize)> = None;
            for (i, (_, list)) in listed.iter().enumerate().filter(|(i, _)| !taken[*i]) {
                let g = list.iter().filter(|&&k| need[k] > 0).count();
                if g > best.map_or(0, |(bg, _)| bg) {
                    best = Some((g, i));
                }
            }
            let Some((_, i)) = best else { break };
            taken[i] = true;
            let (s, list) = &listed[i];
            chosen.insert(s.codepoint());
            plan.syllables.push(*s);
            for &k in list {
                if need[k] > 0 {
                    need[k] -= 1;
                    by_slot[k].push(*s);
                }
            }
        }
    }
    plan.per_slot = order.iter().copied().zip(by_slot).collect();
    plan.short = order.iter().zip(&need).filter(|&(_, &n)| n > 0).map(|(&s, _)| s).collect();
    plan
}

/// AI로 만들 음절 계획. `taken`은 쓴 획이 이미 채운 슬롯, `written`은 쓴 음절(생성 모델의 참고 글자)이다.
///
/// 빠진 슬롯마다 후보를 하나씩 정해 음절 하나가 여러 슬롯(초·중·종성)을 한꺼번에 덮게 뽑는다(`candidate_plan`, 후보 1개).
/// 풀은 역할 구역을 구할 수 있는(`split::role_layout`) 11,172자 전체이고, 초·중·종성이 모두 쓴 음절에 있어야 한다
/// (생성 모델은 참고 글자가 가진 자모로만 그린다). 동률은 풀 안 순서(코드 포인트)가 앞선 쪽이 먼저다.
pub fn generation_plan(taken: &BTreeSet<Slot>, written: &[Syllable]) -> CandidatePlan {
    let has = |f: fn(&Syllable) -> u8, v: u8| written.iter().any(|w| f(w) == v);
    let pool: Vec<Syllable> = Syllable::all()
        .filter(|s| crate::split::role_layout(s.to_char()).is_some())
        .filter(|s| has(|s| s.l, s.l) && has(|s| s.v, s.v) && has(|s| s.t, s.t))
        .collect();
    let missing: BTreeSet<Slot> = universe(FinalModel::PerLayout).difference(taken).copied().collect();
    candidate_plan(&missing, 1, &[pool], FinalModel::PerLayout)
}

/// 슬롯 → 그 슬롯의 조각을 떼어 올 음절(`generation_plan`이 슬롯마다 하나씩 정한다).
pub fn plan_sources(plan: &CandidatePlan) -> BTreeMap<Slot, Syllable> {
    plan.per_slot.iter().filter_map(|(&slot, from)| Some((slot, *from.first()?))).collect()
}

/// 검수용 글자. 사용자에게 보여 줄 조합 글자는 AI가 만든 음절 그대로가 아니라 조각을 새로 맞춘 것이어야 하므로, 만든 음절·쓴 음절을
/// 뺀 음절 중에서 고른다. 한 글자 안에서 AI 조각의 출처(만든 음절)가 모두 달라야 하고(같은 음절의 조각이 한 글자에 모이면
/// 원본처럼 보인다), 모든 AI 슬롯이 어느 검수 글자에든 한 번은 들어가야 한다. 덮는 슬롯이 가장 많은 글자부터 탐욕으로 뽑는다.
///
/// 그렇게 덮을 수 없는 슬롯(ㅡ 모음의 받침 없는 칸처럼 그 슬롯을 가진 음절이 만든 음절뿐인 경우)은 출처 음절을 그대로 넣는다.
/// 결과는 코드 포인트 순이다.
pub fn review_plan(plan: &CandidatePlan, written: &[Syllable]) -> Vec<Syllable> {
    let sources = plan_sources(plan);
    let excluded: BTreeSet<u32> = plan.syllables.iter().chain(written).map(|s| s.codepoint()).collect();
    // 후보: 출처가 서로 다른 AI 슬롯을 하나 이상 가진 음절. 값은 그 AI 슬롯들.
    let candidates: Vec<(Syllable, Vec<Slot>)> = Syllable::all()
        .filter(|s| !excluded.contains(&s.codepoint()))
        .filter_map(|s| {
            let ai: Vec<Slot> =
                slots(s, FinalModel::PerLayout).into_iter().filter(|x| sources.contains_key(x)).collect();
            let from: BTreeSet<u32> = ai.iter().map(|x| sources[x].codepoint()).collect();
            (!ai.is_empty() && from.len() == ai.len()).then_some((s, ai))
        })
        .collect();
    let mut left: BTreeSet<Slot> = sources.keys().copied().collect();
    let mut out: Vec<Syllable> = Vec::new();
    loop {
        let mut best: Option<(usize, usize)> = None;
        for (i, (_, ai)) in candidates.iter().enumerate() {
            let gain = ai.iter().filter(|x| left.contains(x)).count();
            if gain > best.map_or(0, |(g, _)| g) {
                best = Some((gain, i));
            }
        }
        let Some((_, i)) = best else { break };
        for x in &candidates[i].1 {
            left.remove(x);
        }
        out.push(candidates[i].0);
    }
    for slot in left {
        out.push(sources[&slot]);
    }
    out.sort_by_key(|s| s.codepoint());
    out.dedup_by_key(|s| s.codepoint());
    out
}

/// 검수 글자를 다시 쓸 때 쓸 음절: 글자의 슬롯마다 조각을 만든 음절(쓴 슬롯은 `written_from`, AI 슬롯은 `sources`)이다.
/// 출처를 모르는 슬롯이 하나라도 있으면 그 글자 자신을 더한다. 코드 포인트 순이고 중복이 없다.
pub fn rewrite_list(
    touched: &[Syllable],
    sources: &BTreeMap<Slot, Syllable>,
    written_from: &BTreeMap<Slot, Syllable>,
) -> Vec<Syllable> {
    let mut out: BTreeMap<u32, Syllable> = BTreeMap::new();
    for &s in touched {
        for slot in slots(s, FinalModel::PerLayout) {
            let from = written_from.get(&slot).or_else(|| sources.get(&slot)).copied().unwrap_or(s);
            out.insert(from.codepoint(), from);
        }
    }
    out.into_values().collect()
}
