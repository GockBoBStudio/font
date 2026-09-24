//! 미작성 음절 평가. 표본 목록 A–G의 역할마다 배치에 맞는 칸 영역에 Z자 획을 넣는다.
//! 영역끼리 떨어져 있으므로 어느 표본을 섞어도 부딪치지 않는 것이 정상이고, 영역을 바꾼 표본으로 대조군을 만든다.

use font_core::{
    coverage::{slots, Rules, Slot},
    evaluate::{evaluate, HELD_OUT_WORDS},
    glyphs::MODEL,
    jamo::{Syllable, SYLLABLE_COUNT},
};
use ink_contract::{InkSample, Role, Stroke, VowelLayout};

mod common;
use common::{first_of, sample_strokes, A_TO_D, A_TO_G};

type Rect = (f64, f64, f64, f64);

/// 역할이 차지하는 칸 영역(x0, y0, x1, y1, y 아래). `gen_ink_fixtures.py`의 배치 영역을 단순화했다.
/// 초성 그룹은 세로와 가로·섞임으로만 나뉘므로 가로·섞임의 초성 영역은 같다.
fn regions(s: Syllable, role: Role) -> Vec<Rect> {
    let fin = s.has_final();
    let vowel = s.layout().vowel;
    match (role, vowel) {
        (Role::L, VowelLayout::Vertical) => vec![(0.10, 0.15, 0.40, if fin { 0.45 } else { 0.75 })],
        (Role::L, _) => vec![(0.15, 0.08, 0.55, 0.28)],
        (Role::V, VowelLayout::Vertical) => vec![(0.60, 0.08, 0.85, if fin { 0.60 } else { 0.90 })],
        (Role::V, VowelLayout::Horizontal) => vec![(0.10, 0.35, 0.90, 0.55)],
        (Role::V, VowelLayout::Mixed) => {
            vec![(0.10, 0.36, 0.55, 0.55), (0.65, 0.05, 0.85, if fin { 0.60 } else { 0.90 })]
        }
        (Role::T, _) => vec![(0.20, 0.68, 0.80, 0.92)],
    }
}

/// Z자 샘플: 가운데를 가로지르므로 영역을 키우면 칸 안의 다른 자모와 반드시 만난다.
fn z(template: &Stroke, (x0, y0, x1, y1): Rect) -> Vec<InkSample> {
    [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
        .iter()
        .enumerate()
        .map(|(i, &(x, y))| InkSample { x, y, t_ms: i as f64 * 16.0, ..template.samples[0] })
        .collect()
}

/// `groups`의 표본마다 역할별 영역 획. `custom`이 영역을 주면 그 영역을 쓴다. `last` 표본은 맨 나중에 확정해
/// 겹치는 슬롯의 최신 제공자가 되게 한다.
fn strokes(
    groups: &[char],
    custom: impl Fn(Syllable, Role) -> Option<Vec<Rect>>,
    last: Option<Syllable>,
) -> Vec<Stroke> {
    let mut out = sample_strokes(groups, |s, r, t| {
        custom(s, r).unwrap_or_else(|| regions(s, r)).into_iter().map(|rect| z(t, rect)).collect()
    });
    out.sort_by_key(|x| last.is_some_and(|l| l.codepoint() == x.syllable));
    out
}

#[test]
fn separated_samples_do_not_collide_when_mixed() {
    let e = evaluate(&strokes(&A_TO_G, |_, _| None, None), Rules::NONE);
    assert!(e.reproduced.count > 0 && e.reproduced.count <= 119);
    // 같은 중성을 여러 표본이 제공하면 나중 표본만 쓰므로, 작성한 음절 일부는 재조합이 된다.
    assert_eq!(e.reproduced.count + e.written_recombined, 119);
    assert_eq!(e.reproduced.count + e.recombined.count, SYLLABLE_COUNT as usize);
    assert_eq!((e.reproduced.max, e.recombined.max), (0.0, 0.0), "{:?}", e.worst.first());
    assert!(e.worst.is_empty());
    assert_eq!(e.words.len(), HELD_OUT_WORDS.len());
    assert!(e.words.iter().all(|(_, chars)| chars.iter().all(|(_, s)| s.is_some())), "평가 단어는 모두 매핑");
}

#[test]
fn sample_that_only_fits_itself_is_caught() {
    // 가: 중성을 오른쪽 끝에 좁게 쓰고 초성을 다른 표본의 중성 자리까지 길게 쓴다. 가 자신은 맞고 섞으면 부딪친다.
    let x = first_of('A');
    let custom = |s: Syllable, r: Role| {
        (s == x).then(|| match r {
            Role::L => vec![(0.10, 0.15, 0.70, 0.75)],
            _ => vec![(0.80, 0.08, 0.88, 0.90)],
        })
    };
    let e = evaluate(&strokes(&A_TO_G, custom, Some(x)), Rules::NONE);
    assert_eq!(e.reproduced.max, 0.0, "가는 원본 재현이고 부딪치지 않는다");
    assert!(e.recombined.max > 0.0);
    let initial = slots(x, MODEL)[0];
    assert!(matches!(initial, Slot::Initial { .. }));
    assert!(!e.worst.is_empty());
    for s in &e.worst {
        let (a, b) = s.pair.unwrap();
        assert!(a == initial || b == initial, "{} {a} × {b}", s.ch);
        assert!(!s.reproduced && s.ch != x.to_char());
    }
}

#[test]
fn baseline_follows_a_touching_style() {
    // 모든 표본에서 초성을 자기 중성에 닿게 쓰는 필체: 원본 재현도 겹치므로 재조합만 따로 튀지 않는다.
    let touching = |s: Syllable, r: Role| {
        (r == Role::L).then(|| {
            let (x0, y0, x1, y1) = regions(s, r)[0];
            match s.layout().vowel {
                VowelLayout::Vertical => vec![(x0, y0, 0.70, y1)],
                _ => vec![(x0, y0, x1, 0.42)],
            }
        })
    };
    let e = evaluate(&strokes(&A_TO_G, touching, None), Rules::NONE);
    assert!(e.reproduced.mean > 0.0, "{:?}", e.reproduced);
    assert!(e.recombined.mean > 0.0, "{:?}", e.recombined);
    let ratio = e.recombined.mean / e.reproduced.mean;
    assert!((0.5..2.0).contains(&ratio), "{:?} / {:?}", e.recombined, e.reproduced);
}

#[test]
fn reused_final_keeps_its_source_sample() {
    // C 첫 표본의 종성을 키우면, 재사용 규칙으로 그 종성을 받는 다른 배치의 음절도 부딪친다.
    let big = first_of('C');
    let custom = |s: Syllable, r: Role| (s == big && r == Role::T).then(|| vec![(0.05, 0.05, 0.95, 0.95)]);
    let e = evaluate(&strokes(&A_TO_D, custom, None), Rules { reuse_final: true, compound_final: false });
    assert_eq!(e.reproduced.count + e.recombined.count, SYLLABLE_COUNT as usize);
    let reused_layouts: Vec<_> = e
        .worst
        .iter()
        .filter_map(|s| {
            let (a, b) = s.pair?;
            [a, b].into_iter().find_map(|x| match x {
                Slot::Final { t, layout } if t == big.t => layout,
                _ => None,
            })
        })
        .collect();
    assert!(reused_layouts.iter().any(|&l| l != big.layout().vowel), "{reused_layouts:?}");
}
