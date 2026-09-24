//! 손글씨 실험(JAMO_PIPELINE 「손글씨 실험 절차」).
//!
//! 폰트 대리 검증(`initial_groups.py`, `compound_finals.py`)과 같은 비교를 실제로 쓴 획에 한다. 역할별 획이 이미 나뉘어
//! 있으므로 윤곽을 뽑지 않는다. 앱의 재사용·합성처럼 모두 쓴 자리 그대로(오프셋 0) 64×64 래스터로 잰다.
//! 점수는 쌍마다 1칸 허용 F1과 IoU이고, 묶음(초성·종성·슬롯)마다 평균을 낸 뒤 묶음끼리 다시 평균한다.
//! 표본이 많은 자모가 평균을 좌우하지 않게 하려는 것이며 폰트 실험과 같다.

use std::collections::{BTreeMap, BTreeSet};

use ink_contract::{Role, Stroke, VowelLayout};

use crate::{
    coverage::Slot,
    glyphs::{components, MODEL},
    jamo::{compound_final_parts, Syllable},
    outline::{side_by_side, stroke_outline, EmBox, Outline},
    raster::{rasterize, Mask},
};

/// 비교 종류 하나의 평균.
#[derive(Debug, Clone, PartialEq)]
pub struct PairScore {
    pub kind: String,
    /// 평균에 든 묶음 수(초성·종성·겹받침 슬롯).
    pub groups: usize,
    pub pairs: usize,
    pub f1: f64,
    pub iou: f64,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Experiment {
    /// 초성을 칸(배치 × 받침 유무)끼리 제자리 비교. 종류는 `initial_groups.py`의 `PAIR_KINDS`와 같다.
    /// 같은 칸 기준선이 있는 초성(실험 목록의 초성)만 센다.
    pub initials: Vec<PairScore>,
    /// 같은 종성을 다른 배치에서 쓴 것과 제자리 비교(`Rules::reuse_final`). 기준선은 같은 배치의 다른 표본이며,
    /// 기준선이 있는 종성(실험 목록에서는 사실상 ㄴ)만 센다.
    pub final_reuse: Vec<PairScore>,
    /// 직접 쓴 겹받침 슬롯과 같은 배치 홑받침 슬롯으로 만든 합성·대조군 비교(`Rules::compound_final`).
    pub compound: Vec<PairScore>,
}

/// 모음 배치를 대표 모음으로 적는다. 폰트 실험 표기와 같다.
fn shape(layout: VowelLayout) -> char {
    match layout {
        VowelLayout::Vertical => 'ㅏ',
        VowelLayout::Horizontal => 'ㅗ',
        VowelLayout::Mixed => 'ㅘ',
    }
}

const LAYOUTS: [VowelLayout; 3] = [VowelLayout::Vertical, VowelLayout::Horizontal, VowelLayout::Mixed];

fn cross(a: VowelLayout, b: VowelLayout) -> String {
    let (x, y) = if a <= b { (a, b) } else { (b, a) };
    format!("{}↔{}", shape(x), shape(y))
}

fn finals(has_final: bool) -> &'static str {
    if has_final {
        "(받침)"
    } else {
        "(민)"
    }
}

/// 초성 비교 종류와 그중 기준선.
fn initial_kinds() -> (Vec<String>, Vec<String>) {
    let baseline: Vec<String> = [false, true].iter().map(|&f| format!("기준선{}", finals(f))).collect();
    let mut out = baseline.clone();
    for (a, b) in [(1, 2), (0, 2), (0, 1)] {
        out.extend([false, true].iter().map(|&f| format!("{}{}", cross(LAYOUTS[a], LAYOUTS[b]), finals(f))));
    }
    out.extend(LAYOUTS.iter().map(|&l| format!("받침유무({})", shape(l))));
    (out, baseline)
}

/// 종성 비교 종류와 그중 기준선.
fn final_kinds() -> (Vec<String>, Vec<String>) {
    let baseline = vec!["기준선".to_owned()];
    let mut out = baseline.clone();
    out.extend([(0, 1), (0, 2), (1, 2)].map(|(a, b)| cross(LAYOUTS[a], LAYOUTS[b])));
    (out, baseline)
}

pub const COMPOUND_KINDS: [&str; 3] = ["합성", "겹치기", "뒤바꿈"];

fn mean(v: impl Iterator<Item = f64>) -> f64 {
    let (sum, n) = v.fold((0.0, 0), |(s, n), x| (s + x, n + 1));
    if n == 0 {
        0.0
    } else {
        sum / n as f64
    }
}

/// 종류 → 묶음 → 쌍 점수(F1, IoU).
struct Acc<K>(BTreeMap<String, BTreeMap<K, Vec<(f64, f64)>>>);

impl<K: Ord + Clone> Acc<K> {
    fn new() -> Self {
        Self(BTreeMap::new())
    }

    fn add(&mut self, kind: String, group: K, a: &Mask, b: &Mask) {
        self.0.entry(kind).or_default().entry(group).or_default().push((a.f1(b), a.iou(b)));
    }

    /// `kinds` 순서의 평균. 사례가 없는 종류도 0개로 남겨 보고서에서 빈칸을 알 수 있게 한다.
    /// `baseline`의 모든 종류에 쌍이 있는 묶음만 센다. 기준선과 다른 비교가 같은 자모 집합의 평균이어야 둘을 견줄
    /// 수 있다. 표준 목록만으로는 초성·종성 대부분이 기준선 일부에만 쌍이 있다.
    fn finish(mut self, kinds: &[String], baseline: &[String]) -> Vec<PairScore> {
        if let Some((first, rest)) = baseline.split_first() {
            let keys =
                |k: &String| -> BTreeSet<K> { self.0.get(k).into_iter().flat_map(|g| g.keys().cloned()).collect() };
            let with_baseline = rest.iter().fold(keys(first), |acc, k| &acc & &keys(k));
            for groups in self.0.values_mut() {
                groups.retain(|k, _| with_baseline.contains(k));
            }
        }
        kinds
            .iter()
            .map(|kind| {
                let groups = self.0.get(kind);
                let per_group: Vec<(f64, f64)> = groups
                    .into_iter()
                    .flat_map(|g| g.values())
                    .map(|p| (mean(p.iter().map(|x| x.0)), mean(p.iter().map(|x| x.1))))
                    .collect();
                PairScore {
                    kind: kind.clone(),
                    groups: per_group.len(),
                    pairs: groups.map_or(0, |g| g.values().map(Vec::len).sum()),
                    f1: mean(per_group.iter().map(|x| x.0)),
                    iou: mean(per_group.iter().map(|x| x.1)),
                }
            })
            .collect()
    }
}

/// 표본마다 `role` 획을 모은 음절과 래스터. 음절에 없는 역할(받침 없는 음절의 종성 획)은 버린다.
fn role_masks(strokes: &[Stroke], role: Role, em: EmBox) -> Vec<(Syllable, Mask)> {
    let mut by_sample: BTreeMap<&str, (Syllable, Outline)> = BTreeMap::new();
    for s in strokes.iter().filter(|s| s.role == role) {
        let Some(syl) = Syllable::decompose(s.syllable) else { continue };
        if role == Role::T && !syl.has_final() {
            continue;
        }
        by_sample.entry(&s.sample_id).or_insert_with(|| (syl, Outline::default())).1.extend(stroke_outline(s, em));
    }
    by_sample.into_values().map(|(syl, o)| (syl, rasterize(&o.path, em))).collect()
}

/// 표본 쌍마다 `kind`가 주는 (묶음, 종류)로 모은다. 비교하지 않을 쌍(다른 자모 등)은 `kind`가 `None`을 준다.
fn pairwise(masks: &[(Syllable, Mask)], kind: impl Fn(&Syllable, &Syllable) -> Option<(u8, String)>) -> Acc<u8> {
    let mut acc = Acc::new();
    for (i, (a, ma)) in masks.iter().enumerate() {
        for (b, mb) in &masks[i + 1..] {
            if let Some((group, kind)) = kind(a, b) {
                acc.add(kind, group, ma, mb);
            }
        }
    }
    acc
}

/// 쓴 획 전체를 비교한다. `strokes`는 확정 순서여야 한다(겹받침 비교가 생성과 같은 슬롯 표본을 쓴다).
pub fn analyze(strokes: &[Stroke]) -> Experiment {
    let em = EmBox::DEFAULT;

    let initials = pairwise(&role_masks(strokes, Role::L, em), |a, b| {
        if a.l != b.l {
            return None;
        }
        let (la, lb) = (a.layout().vowel, b.layout().vowel);
        let kind = match (la == lb, a.has_final() == b.has_final()) {
            (true, true) => format!("기준선{}", finals(a.has_final())),
            (false, true) => format!("{}{}", cross(la, lb), finals(a.has_final())),
            (true, false) => format!("받침유무({})", shape(la)),
            (false, false) => return None,
        };
        Some((a.l, kind))
    });
    let final_reuse = pairwise(&role_masks(strokes, Role::T, em), |a, b| {
        if a.t != b.t {
            return None;
        }
        let (la, lb) = (a.layout().vowel, b.layout().vowel);
        Some((a.t, if la == lb { "기준선".to_owned() } else { cross(la, lb) }))
    });

    // 생성과 같은 슬롯 컴포넌트를 쓴다. 겹받침·두 홑받침이 모두 직접 표본인 슬롯만 비교한다.
    let mut compound = Acc::new();
    let parts = components(strokes, MODEL, em);
    for (&slot, direct) in &parts {
        let Slot::Final { t, layout } = slot else { continue };
        let Some((front, back)) = compound_final_parts(t) else { continue };
        let (Some(f), Some(b)) =
            (parts.get(&Slot::Final { t: front, layout }), parts.get(&Slot::Final { t: back, layout }))
        else {
            continue;
        };
        let target = rasterize(&direct.outline.path, em);
        let mut overlay = f.outline.clone();
        overlay.extend(b.outline.clone());
        let candidates = [side_by_side(&f.outline, &b.outline), overlay, side_by_side(&b.outline, &f.outline)];
        for (kind, o) in COMPOUND_KINDS.iter().zip(&candidates) {
            compound.add((*kind).to_owned(), slot, &rasterize(&o.path, em), &target);
        }
    }

    let ((initial_kinds, initial_baseline), (final_kinds, final_baseline)) = (initial_kinds(), final_kinds());
    Experiment {
        initials: initials.finish(&initial_kinds, &initial_baseline),
        final_reuse: final_reuse.finish(&final_kinds, &final_baseline),
        compound: compound.finish(&COMPOUND_KINDS.map(str::to_owned), &[]),
    }
}
