//! 손글씨 실험 목록과 비교. 역할마다 칸 영역에 Z자 획을 넣어, 어느 칸끼리 초성 모양이 같은지 정해 둔 필체를 만든다.

use std::collections::{BTreeMap, BTreeSet};

use font_core::{
    coverage::{experiment_samples, sample_groups, EXPERIMENT_INITIALS, MIXED_FINAL_BRANCHES},
    experiment::{analyze, PairScore},
    jamo::{initial_vowel_group, Syllable, INITIAL_VOWEL_GROUPS, L_CHARS, T_CHARS, V_CHARS},
};
use ink_contract::{Role, Stroke};

mod common;
use common::{regions, syllable_strokes, z, Rect};

/// 초성 모양이 모음 묶음(6그룹)마다 다른 필체. 묶음마다 1칸 허용 F1이 구분할 만큼(64×64에서 4칸 이상) 옮겨, 어느 두 묶음도 같지 않다
/// (공용 `regions_by_initial_group`의 이동은 한두 칸이라 F1이 구분하지 못한다). 겹받침은 두 홑받침을 좌우로 나란히 쓴다.
fn six_group_hand(s: Syllable, role: Role) -> Vec<Rect> {
    if role == Role::T && font_core::jamo::compound_final_parts(s.t).is_some() {
        return vec![(0.20, 0.68, 0.50, 0.92), (0.50, 0.68, 0.80, 0.92)];
    }
    let mut r = regions(s, role);
    let group = initial_vowel_group(s.v);
    if role == Role::L && group > 1 {
        for rect in &mut r {
            rect.0 += 0.07 * f64::from(group - 1);
            rect.2 += 0.07 * f64::from(group - 1);
        }
    }
    r
}

/// `six_group_hand`에서 종성 모양을 섞임 배치의 두 번째 갈래(ㅝㅞㅟ)만 옮긴 필체.
fn branch_hand(s: Syllable, role: Role) -> Vec<Rect> {
    let mut r = six_group_hand(s, role);
    if role == Role::T && MIXED_FINAL_BRANCHES[1].contains(V_CHARS[s.v as usize]) {
        for rect in &mut r {
            rect.0 += 0.08;
            rect.2 += 0.08;
        }
    }
    r
}

fn standard() -> Vec<Syllable> {
    sample_groups().into_iter().flat_map(|g| g.syllables).collect()
}

fn written_with(hand: impl Fn(Syllable, Role) -> Vec<Rect>) -> Vec<Stroke> {
    let all = standard().into_iter().chain(experiment_samples());
    syllable_strokes(all, |s, r, t| hand(s, r).into_iter().map(|rect| z(t, rect)).collect())
}

fn written() -> Vec<Stroke> {
    written_with(six_group_hand)
}

fn by_kind(scores: &[PairScore]) -> BTreeMap<&str, &PairScore> {
    scores.iter().map(|s| (s.kind.as_str(), s)).collect()
}

fn l_index(c: char) -> u8 {
    L_CHARS.iter().position(|&x| x == c).unwrap() as u8
}

#[test]
fn experiment_samples_give_every_cell_two_samples() {
    let extra = experiment_samples();
    let standard = standard();
    let standard_codepoints: BTreeSet<u32> = standard.iter().map(|s| s.codepoint()).collect();
    let codepoints: BTreeSet<u32> = extra.iter().map(|s| s.codepoint()).collect();
    assert_eq!(codepoints.len(), extra.len());
    assert!(codepoints.is_disjoint(&standard_codepoints));
    assert_eq!(extra.len(), 23, "{}", extra.len());

    // 칸(초성 × 모음 묶음 × 받침 유무)마다 표본이 둘 이상이다. ㅡ 묶음의 받침 없는 칸은 음절이 초성당 하나뿐이라 뺀다.
    let mut cells: BTreeMap<(u8, u8, bool), usize> = BTreeMap::new();
    for s in standard.iter().chain(&extra) {
        *cells.entry((s.l, initial_vowel_group(s.v), s.has_final())).or_default() += 1;
    }
    for l in EXPERIMENT_INITIALS.map(l_index) {
        for (group, vowels) in INITIAL_VOWEL_GROUPS.iter().enumerate() {
            for fin in [false, true] {
                let n = cells.get(&(l, group as u8, fin)).copied().unwrap_or(0);
                if vowels.chars().count() == 1 && !fin {
                    assert_eq!(n, 1, "{} {group} {fin}", L_CHARS[l as usize]);
                } else {
                    assert!(n >= 2, "{} {group} {fin}: {n}", L_CHARS[l as usize]);
                }
            }
        }
    }
    // 추가한 음절은 초성 실험 초성이거나 종성 갈래 비교용 ㄱ 초성이다. 받침은 없음·ㄴ·ㄱ뿐이다.
    let giyeok = l_index('ㄱ');
    assert!(extra.iter().all(|s| EXPERIMENT_INITIALS.contains(&L_CHARS[s.l as usize]) || s.l == giyeok));
    assert!(extra.iter().all(|s| s.t == 0 || matches!(T_CHARS[s.t as usize], Some('ㄴ' | 'ㄱ'))));

    // 종성 ㄱ·ㄴ은 섞임 배치의 두 갈래마다 표본이 둘 이상이라 같은 갈래 쌍과 다른 갈래 쌍이 모두 생긴다.
    for t_char in ['ㄱ', 'ㄴ'] {
        let t = T_CHARS.iter().position(|&c| c == Some(t_char)).unwrap() as u8;
        for branch in MIXED_FINAL_BRANCHES {
            let n =
                standard.iter().chain(&extra).filter(|s| s.t == t && branch.contains(V_CHARS[s.v as usize])).count();
            assert!(n >= 2, "{t_char} {branch}: {n}");
        }
    }
}

#[test]
fn group_hand_matches_within_cells_only() {
    let e = analyze(&written());
    let initials = by_kind(&e.initials);
    // 같은 칸 기준선이 있는 초성은 실험 초성 둘뿐이다.
    assert!(e.initials.iter().all(|s| s.groups == EXPERIMENT_INITIALS.len()), "{:?}", e.initials);
    assert_eq!(e.initials.len(), 5);
    for kind in ["기준선(민)", "기준선(받침)"] {
        assert_eq!(initials[kind].f1, 1.0, "{:?}", initials[kind]);
    }
    for kind in ["다른묶음(민)", "다른묶음(받침)", "받침유무"] {
        assert!(initials[kind].f1 < 0.95, "{:?}", initials[kind]);
    }

    // 묶음 쌍 15개 × 민·받침마다 쌍이 있고, 묶음마다 초성 모양이 달라 어느 쌍도 같지 않다.
    assert_eq!(e.initial_pairs.len(), 30);
    assert!(e.initial_pairs.iter().all(|s| s.pairs > 0 && s.groups == 19), "{:?}", e.initial_pairs);
    assert!(e.initial_pairs.iter().all(|s| s.f1 < 1.0), "{:?}", e.initial_pairs);

    // 종성은 배치와 무관하게 같은 자리라 재사용이 기준선과 같다. 갈래 종류도 이 필체에서는 같다.
    assert!(e.final_reuse.iter().all(|s| s.f1 == 1.0), "{:?}", e.final_reuse);
    let finals = e.final_reuse[0].groups;
    assert!(finals >= 1);
    assert!(e.final_reuse[..4].iter().all(|s| s.groups == finals), "{:?}", e.final_reuse);
    // 갈래 종류는 둘 다 쌍이 있는 종성(실험 목록이 만든 ㄱ·ㄴ)만 세고, 두 종류가 같은 종성 집합이다.
    let finals = by_kind(&e.final_reuse);
    assert_eq!(finals["ㅘ형 같은 갈래"].groups, finals["ㅘ형 다른 갈래"].groups);
    assert!(finals["ㅘ형 같은 갈래"].groups >= 2, "{:?}", e.final_reuse);

    // 표준 목록은 겹받침 11종과 홑받침을 배치마다 직접 받는다.
    let compound = by_kind(&e.compound);
    assert!(e.compound.iter().all(|s| s.groups == 11 * 3), "{:?}", e.compound);
    assert!(compound["합성"].f1 > compound["겹치기"].f1, "{:?}", e.compound);
}

#[test]
fn mixed_branch_comparison_sees_a_branch_specific_final() {
    let same = analyze(&written());
    let split = analyze(&written_with(branch_hand));
    let (same, split) = (by_kind(&same.final_reuse), by_kind(&split.final_reuse));
    // 같은 갈래끼리는 어느 필체에서도 같고, 갈래마다 종성이 다른 필체에서만 다른 갈래끼리가 달라진다.
    assert_eq!(split["ㅘ형 같은 갈래"].f1, 1.0, "{:?}", split["ㅘ형 같은 갈래"]);
    assert!(split["ㅘ형 다른 갈래"].f1 < 0.95, "{:?}", split["ㅘ형 다른 갈래"]);
    assert_eq!(same["ㅘ형 다른 갈래"].f1, 1.0, "{:?}", same["ㅘ형 다른 갈래"]);
    assert!(split["ㅘ형 같은 갈래"].pairs > 0 && split["ㅘ형 다른 갈래"].pairs > 0);
    assert_eq!(split["ㅘ형 같은 갈래"].groups, split["ㅘ형 다른 갈래"].groups);
}

#[test]
fn missing_kinds_are_reported_empty() {
    let e = analyze(&[]);
    assert!(e
        .initials
        .iter()
        .chain(&e.initial_pairs)
        .chain(&e.final_reuse)
        .chain(&e.compound)
        .all(|s| s.pairs == 0 && s.groups == 0));
    assert_eq!(e.initials.len(), 5);
    assert_eq!(e.initial_pairs.len(), 30);
    assert_eq!(e.final_reuse.len(), 6);
}

#[test]
fn initials_without_baseline_do_not_move_the_rows() {
    // ㅅ의 같은 칸(묶음 × 받침 유무) 쌍을 모두 지워 기준선이 없게 만든 뒤 ㅅ의 ㅘ묶음 초성을 아래로 내려 쓴다. 기준선이 없는
    // 초성은 평균에서 빠지므로 결과는 ㅅ의 초성 모양과 무관해야 한다.
    let s_l = l_index('ㅅ');
    let without_s_pairs = |strokes: Vec<Stroke>| -> Vec<Stroke> {
        // ㅅ은 칸마다 표본 하나만 남긴다(칸 안에 쌍이 없다).
        let mut kept: BTreeMap<(u8, bool), String> = BTreeMap::new();
        strokes
            .into_iter()
            .filter(|x| {
                let s = Syllable::decompose(x.syllable).unwrap();
                s.l != s_l
                    || *kept.entry((initial_vowel_group(s.v), s.has_final())).or_insert_with(|| x.sample_id.clone())
                        == x.sample_id
            })
            .collect()
    };
    let odd = |s: Syllable, r: Role| {
        if s.l == s_l && r == Role::L && initial_vowel_group(s.v) == 4 {
            vec![(0.15, 0.40, 0.55, 0.60)]
        } else {
            six_group_hand(s, r)
        }
    };
    let normal = analyze(&without_s_pairs(written()));
    let moved = analyze(&without_s_pairs(written_with(odd)));
    assert_eq!(moved.initials, normal.initials);
    assert!(normal.initials.iter().all(|s| s.groups == 1), "{:?}", normal.initials);
}
