//! 손글씨 실험 목록과 비교. 역할마다 칸 영역에 Z자 획을 넣어, 어느 칸끼리 초성 모양이 같은지 정해 둔 필체를 만든다.

use std::collections::{BTreeMap, BTreeSet};

use font_core::{
    coverage::{experiment_samples, sample_groups, EXPERIMENT_INITIALS},
    experiment::{analyze, PairScore},
    jamo::{Syllable, L_CHARS, T_CHARS},
};
use ink_contract::{Role, Stroke, VowelLayout};

mod common;
use common::{regions, syllable_strokes, z, Rect};

/// 초성 모양이 배치(세로 / 그 밖 × 받침 유무)만 따르는 필체(`regions`). 앱의 초성 6그룹보다 거칠어 같은 배치의 묶음끼리는 초성이 같다. 겹받침은 두 홑받침을 좌우로 나란히 쓴다.
fn four_group_hand(s: Syllable, role: Role) -> Vec<Rect> {
    if role == Role::T && font_core::jamo::compound_final_parts(s.t).is_some() {
        return vec![(0.20, 0.68, 0.50, 0.92), (0.50, 0.68, 0.80, 0.92)];
    }
    regions(s, role)
}

fn standard() -> Vec<Syllable> {
    sample_groups().into_iter().flat_map(|g| g.syllables).collect()
}

fn written_with(hand: impl Fn(Syllable, Role) -> Vec<Rect>) -> Vec<Stroke> {
    let all = standard().into_iter().chain(experiment_samples());
    syllable_strokes(all, |s, r, t| hand(s, r).into_iter().map(|rect| z(t, rect)).collect())
}

fn written() -> Vec<Stroke> {
    written_with(four_group_hand)
}

fn by_kind(scores: &[PairScore]) -> BTreeMap<&str, &PairScore> {
    scores.iter().map(|s| (s.kind.as_str(), s)).collect()
}

#[test]
fn experiment_samples_give_every_cell_two_vowels() {
    let extra = experiment_samples();
    let standard: BTreeSet<u32> = standard().iter().map(|s| s.codepoint()).collect();
    let codepoints: BTreeSet<u32> = extra.iter().map(|s| s.codepoint()).collect();
    assert_eq!(codepoints.len(), extra.len());
    assert!(codepoints.is_disjoint(&standard));
    assert!(extra.len() <= 48, "{}", extra.len());

    let mut cells: BTreeMap<(char, VowelLayout, bool), usize> = BTreeMap::new();
    for s in standard.iter().chain(&codepoints).filter_map(|&c| Syllable::decompose(c)) {
        *cells.entry((L_CHARS[s.l as usize], s.layout().vowel, s.has_final())).or_default() += 1;
    }
    for l in EXPERIMENT_INITIALS {
        for layout in [VowelLayout::Vertical, VowelLayout::Horizontal, VowelLayout::Mixed] {
            for fin in [false, true] {
                assert!(cells.get(&(l, layout, fin)).copied().unwrap_or(0) >= 2, "{l} {layout:?} {fin}");
            }
        }
    }
    assert!(extra.iter().all(|s| s.t == 0 || T_CHARS[s.t as usize] == Some('ㄴ')));
}

#[test]
fn layout_hand_matches_within_layouts_only() {
    let e = analyze(&written());
    let initials = by_kind(&e.initials);
    // 6그룹 표준 목록은 초성 19개 모두에게 같은 칸(배치 × 받침 유무)의 표본을 둘 이상 주므로 모든 초성이 같은 수로 든다.
    assert!(e.initials.iter().all(|s| s.groups == 19), "{:?}", e.initials);
    for kind in ["기준선(민)", "기준선(받침)", "ㅗ↔ㅘ(민)", "ㅗ↔ㅘ(받침)", "받침유무(ㅗ)", "받침유무(ㅘ)"]
    {
        assert_eq!(initials[kind].f1, 1.0, "{:?}", initials[kind]);
    }
    for kind in ["ㅏ↔ㅗ(민)", "ㅏ↔ㅘ(받침)", "받침유무(ㅏ)"] {
        assert!(initials[kind].f1 < 0.9, "{:?}", initials[kind]);
    }
    assert_eq!(e.initials.len(), 11);

    // 종성은 배치와 무관하게 같은 자리라 재사용이 기준선과 같다. 모든 줄이 같은 종성 집합이다.
    let finals = e.final_reuse[0].groups;
    assert!(finals >= 1);
    assert!(e.final_reuse.iter().all(|s| s.groups == finals && s.f1 == 1.0), "{:?}", e.final_reuse);

    // 표준 목록은 겹받침 11종과 홑받침을 배치마다 직접 받는다.
    let compound = by_kind(&e.compound);
    assert!(e.compound.iter().all(|s| s.groups == 11 * 3), "{:?}", e.compound);
    assert!(compound["합성"].f1 > compound["겹치기"].f1, "{:?}", e.compound);
}

#[test]
fn missing_kinds_are_reported_empty() {
    let e = analyze(&[]);
    assert!(e.initials.iter().chain(&e.final_reuse).chain(&e.compound).all(|s| s.pairs == 0 && s.groups == 0));
    assert_eq!(e.final_reuse.len(), 4);
}

#[test]
fn initials_without_baseline_do_not_move_the_rows() {
    // ㄷ의 같은 칸(배치 × 받침 유무) 쌍을 모두 지워 기준선이 없게 만든 뒤 섞임 초성을 아래로 내려 쓴다. 기준선이 없는 초성은
    // 평균에서 빠지므로 결과는 ㄷ의 섞임 초성 모양과 무관해야 한다.
    let d = L_CHARS.iter().position(|&c| c == 'ㄷ').unwrap() as u8;
    let without_d_pairs = |strokes: Vec<Stroke>| -> Vec<Stroke> {
        let mut seen = BTreeSet::new();
        strokes
            .into_iter()
            .filter(|x| {
                let s = Syllable::decompose(x.syllable).unwrap();
                // ㄷ은 칸마다 표본 하나만 남긴다(칸 안에 쌍이 없다).
                s.l != d
                    || seen.contains(&(s.layout().vowel, s.has_final(), x.syllable))
                    || !seen.iter().any(|&(l, f, _)| l == s.layout().vowel && f == s.has_final())
                        && seen.insert((s.layout().vowel, s.has_final(), x.syllable))
            })
            .collect()
    };
    let odd = |s: Syllable, r: Role| {
        if s.l == d && r == Role::L && s.layout().vowel == VowelLayout::Mixed {
            vec![(0.15, 0.40, 0.55, 0.60)]
        } else {
            four_group_hand(s, r)
        }
    };
    let normal = analyze(&without_d_pairs(written()));
    let moved = analyze(&without_d_pairs(written_with(odd)));
    assert_eq!(moved.initials, normal.initials);
    assert!(normal.initials.iter().all(|s| s.groups == 18), "{:?}", normal.initials);
}
