//! 미작성 음절 평가. 표본 목록 A–M의 역할마다 배치에 맞는 칸 영역에 Z자 획을 넣는다.
//! 영역끼리 떨어져 있으므로 어느 표본을 섞어도 부딪치지 않는 것이 정상이고, 영역을 바꾼 표본으로 대조군을 만든다.

use font_core::{
    coverage::{slots, Rules, Slot, SlotPath},
    evaluate::{evaluate, HELD_OUT_WORDS},
    glyphs::{generate_with, MODEL},
    jamo::{Syllable, SYLLABLE_COUNT},
};
use ink_contract::{Role, Stroke, VowelLayout};

mod common;
use common::{first_of, regions, sample_strokes, z, Rect, ALL, BASE};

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
    let e = evaluate(&strokes(&ALL, |_, _| None, None), Rules::NONE);
    assert!(e.reproduced.count > 0 && e.reproduced.count <= 236);
    // 같은 중성을 여러 표본이 제공하면 나중 표본만 쓰므로, 작성한 음절 일부는 재조합이 된다.
    assert_eq!(e.reproduced.count + e.written_recombined, 236);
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
    let e = evaluate(&strokes(&ALL, custom, Some(x)), Rules::NONE);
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
    let e = evaluate(&strokes(&ALL, touching, None), Rules::NONE);
    assert!(e.reproduced.mean > 0.0, "{:?}", e.reproduced);
    assert!(e.recombined.mean > 0.0, "{:?}", e.recombined);
    let ratio = e.recombined.mean / e.reproduced.mean;
    assert!((0.5..2.0).contains(&ratio), "{:?} / {:?}", e.recombined, e.reproduced);
}

#[test]
fn reused_final_keeps_its_source_sample() {
    // 기본 12칸에서 세로 배치 종성 8개(ㅆ ㅇ ㅈ ㅊ ㅋ ㅌ ㅍ ㅎ)는 다른 배치의 표본을 재사용한다. 재사용 슬롯은 원본 슬롯을 가리키고,
    // 그 원본의 종성을 키우면 재사용받는 쪽도 함께 부딪친다(원본이 아니라 다른 표본을 가리키면 이 둘이 어긋난다).
    let rules = Rules { reuse_final: true, compound_final: false };
    let base = strokes(&BASE, |_, _| None, None);
    let report = generate_with(&base, "T", 0, rules).unwrap().report;
    assert_eq!(report.derived.len(), 8);
    let (slot, path) = report.derived[0];
    let SlotPath::Reuse(source_slot) = path else { panic!("{path:?}") };
    let (Slot::Final { t, layout: to }, Slot::Final { t: from_t, layout: from }) = (slot, source_slot) else {
        panic!("{slot} {source_slot}")
    };
    assert_eq!(t, from_t);
    assert_ne!(from, to);
    // 재사용의 원본 표본: 그 원본 슬롯의 직접 표본(슬롯마다 가장 나중에 확정된 표본).
    let source_id = &report.components.iter().find(|(s, _)| *s == source_slot).unwrap().1;
    let source =
        Syllable::decompose(u32::from_str_radix(source_id.trim_start_matches("sample-"), 16).unwrap()).unwrap();
    assert_eq!((source.t, Some(source.layout().vowel)), (t, from));

    // 그 표본의 종성만 칸 전체로 키운다. 정상 필체는 겹침이 없다.
    let custom = |s: Syllable, r: Role| (s == source && r == Role::T).then(|| vec![(0.05, 0.05, 0.95, 0.95)]);
    assert_eq!(evaluate(&base, rules).recombined.max, 0.0);
    let grown = evaluate(&strokes(&BASE, custom, None), rules);
    assert_eq!(grown.reproduced.count + grown.recombined.count, SYLLABLE_COUNT as usize);
    assert!(grown.recombined.max > 0.0, "{:?}", grown.recombined);
}
