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

/// 직접 표본이 없는 슬롯에 쓸 규칙. 실제 손글씨로 검증하기 전이라 기본은 모두 꺼짐이다.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Rules {
    /// 종성을 다른 모음 배치의 같은 종성 표본으로 채운다(`SlotPath::Reuse`).
    pub reuse_final: bool,
    /// 겹받침을 같은 배치의 홑받침 두 개로 합성한다(`SlotPath::Compound`).
    pub compound_final: bool,
}

impl Rules {
    pub const NONE: Self = Self { reuse_final: false, compound_final: false };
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

/// 작성 화면이 안내할 수 있는 모든 음절(표준 + 실험 + AI 참고 목록, 중복 제외). 안내 글꼴과 역할 영역 표(`guide`)가
/// 이 집합을 덮는다.
pub fn guide_syllables() -> Vec<Syllable> {
    let mut seen = BTreeSet::new();
    sample_groups()
        .into_iter()
        .flat_map(|g| g.syllables)
        .chain(experiment_samples())
        .chain(ai_reference_samples())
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
    let mut need: BTreeMap<Slot, usize> = missing.iter().map(|&s| (s, per_slot)).collect();
    let mut plan = CandidatePlan { per_slot: missing.iter().map(|&s| (s, Vec::new())).collect(), ..Default::default() };
    let mut chosen = BTreeSet::new();
    for pool in pools {
        loop {
            let gain = |s: Syllable| slots(s, model).iter().filter(|x| need.get(x).is_some_and(|&n| n > 0)).count();
            let mut best: Option<(usize, Syllable)> = None;
            for &s in pool.iter().filter(|s| !chosen.contains(&s.codepoint())) {
                let g = gain(s);
                if g > best.map_or(0, |(bg, _)| bg) {
                    best = Some((g, s));
                }
            }
            let Some((_, s)) = best else { break };
            chosen.insert(s.codepoint());
            plan.syllables.push(s);
            for slot in slots(s, model) {
                if let Some(n) = need.get_mut(&slot).filter(|n| **n > 0) {
                    *n -= 1;
                    plan.per_slot.get_mut(&slot).unwrap().push(s);
                }
            }
        }
    }
    plan.short = need.into_iter().filter(|&(_, n)| n > 0).map(|(s, _)| s).collect();
    plan
}
