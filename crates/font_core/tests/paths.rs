//! 슬롯 경로(직접 → 다른 배치 재사용 → 겹받침 합성)와 규칙을 켠 생성. 표본 목록 A–G에 역할마다 fixture 획 하나를 넣는다.

use font_core::{
    coverage::{fallbacks, sample_groups, universe, FinalModel, Rules, Slot, SlotPath},
    glyphs::generate_with,
    jamo::{compound_final_parts, Syllable, SYLLABLE_COUNT, T_CHARS},
    ttf::validate,
};
use ink_contract::{Role, Stroke, VowelLayout};

/// 그룹의 음절마다 역할별 획 하나. 모양은 모두 같은 fixture 획이다.
fn strokes(groups: &[char]) -> Vec<Stroke> {
    let template = ink_contract::fixtures::strokes("layouts_6.json").remove(0);
    sample_groups()
        .into_iter()
        .filter(|g| groups.contains(&g.id))
        .flat_map(|g| g.syllables)
        .flat_map(|s| {
            let roles: &[Role] = if s.has_final() { &[Role::L, Role::V, Role::T] } else { &[Role::L, Role::V] };
            let template = &template;
            roles.iter().enumerate().map(move |(order, &role)| {
                let sample_id = format!("sample-{:04X}", s.codepoint());
                Stroke {
                    stroke_id: format!("{sample_id}-{order}"),
                    sample_id,
                    role,
                    syllable: s.codepoint(),
                    layout: s.layout(),
                    order: order as u32,
                    ..template.clone()
                }
            })
        })
        .collect()
}

const A_TO_D: [char; 4] = ['A', 'B', 'C', 'D'];
const A_TO_G: [char; 7] = ['A', 'B', 'C', 'D', 'E', 'F', 'G'];

fn is_compound_final(s: &Stroke) -> bool {
    s.role == Role::T && compound_final_parts(Syllable::decompose(s.syllable).unwrap().t).is_some()
}

#[test]
fn fallbacks_follow_priority_order() {
    let final_ = |t: char, layout| Slot::Final {
        t: T_CHARS.iter().position(|&c| c == Some(t)).unwrap() as u8,
        layout: Some(layout),
    };
    use VowelLayout::{Horizontal, Mixed, Vertical};
    assert_eq!(
        fallbacks(final_('ㄳ', Vertical)),
        [
            SlotPath::Reuse(final_('ㄳ', Mixed)),
            SlotPath::Reuse(final_('ㄳ', Horizontal)),
            SlotPath::Compound(final_('ㄱ', Vertical), final_('ㅅ', Vertical)),
        ]
    );
    assert_eq!(
        fallbacks(final_('ㄱ', Mixed)),
        [SlotPath::Reuse(final_('ㄱ', Horizontal)), SlotPath::Reuse(final_('ㄱ', Vertical))]
    );
    // 쌍받침은 한 자모라 합성하지 않는다.
    assert_eq!(fallbacks(final_('ㅆ', Horizontal)).len(), 2);

    let all = universe(FinalModel::PerLayout);
    assert!(
        all.iter().filter(|s| !matches!(s, Slot::Final { .. })).all(|&s| fallbacks(s).is_empty()),
        "초성·중성은 직접만"
    );
    let compound = all.iter().filter(|&&s| matches!(fallbacks(s).last(), Some(SlotPath::Compound(..)))).count();
    assert_eq!(compound, 11 * 3);
}

#[test]
fn base_groups_without_rules_leave_finals_missing() {
    let out = generate_with(&strokes(&A_TO_D), "테스트", 0, Rules::NONE).unwrap();
    assert_eq!(out.report.missing_slot_count, 43);
    assert!(out.report.derived.is_empty());
    assert!(out.report.mapped.len() < SYLLABLE_COUNT as usize);

    // 빈 슬롯마다 한 번씩, 받침 보완 그룹 43자를 목록 순서대로 요청한다.
    let supplement = &out.report.supplement;
    let supplementary: Vec<_> =
        sample_groups().into_iter().filter(|g| g.supplementary).flat_map(|g| g.syllables).collect();
    assert_eq!(supplement.iter().map(|q| q.syllable).collect::<Vec<_>>(), supplementary);
    assert!(supplement.iter().all(|q| ['E', 'F', 'G'].contains(&q.group)));
    let requested: Vec<Slot> = supplement.iter().flat_map(|q| q.slots.clone()).collect();
    assert_eq!(requested.iter().collect::<std::collections::BTreeSet<_>>().len(), requested.len());
    assert_eq!(requested.len(), out.report.missing_slot_count);
}

#[test]
fn base_groups_with_final_reuse_map_every_syllable() {
    let rules = Rules { reuse_final: true, compound_final: false };
    let out = generate_with(&strokes(&A_TO_D), "테스트", 0, rules).unwrap();
    assert_eq!(out.report.mapped.len(), SYLLABLE_COUNT as usize);
    assert_eq!(out.report.missing_slot_count, 0);
    assert!(out.report.supplement.is_empty());
    assert_eq!(out.report.derived.len(), 43);
    for (slot, path) in &out.report.derived {
        let (Slot::Final { t, layout }, SlotPath::Reuse(Slot::Final { t: from_t, layout: from_layout })) = (slot, path)
        else {
            panic!("{slot}: {path:?}")
        };
        assert_eq!(t, from_t);
        assert_ne!(layout, from_layout);
        assert!(out.report.components.iter().any(|(s, _)| s == &Slot::Final { t: *t, layout: *from_layout }));
    }
    assert_eq!(validate(&out.ttf).unwrap().mapped.len(), SYLLABLE_COUNT as usize);
}

#[test]
fn rules_never_replace_direct_samples() {
    let written = strokes(&A_TO_G);
    let none = generate_with(&written, "테스트", 0, Rules::NONE).unwrap();
    let all = generate_with(&written, "테스트", 0, Rules { reuse_final: true, compound_final: true }).unwrap();
    assert!(all.report.derived.is_empty());
    assert!(none.report.supplement.is_empty());
    assert_eq!(all.ttf, none.ttf);
}

#[test]
fn skipped_role_is_requested_again() {
    let skipped = sample_groups().into_iter().find(|g| g.id == 'E').unwrap().syllables[0];
    let written: Vec<Stroke> =
        strokes(&A_TO_G).into_iter().filter(|s| !(s.syllable == skipped.codepoint() && s.role == Role::T)).collect();
    let out = generate_with(&written, "테스트", 0, Rules::NONE).unwrap();
    assert_eq!(out.report.missing_slot_count, 1);
    let [request] = &out.report.supplement[..] else { panic!("{:?}", out.report.supplement) };
    assert_eq!((request.syllable, request.group), (skipped, 'E'));
    assert!(matches!(request.slots[..], [Slot::Final { t, .. }] if t == skipped.t));
}

#[test]
fn missing_compound_finals_are_synthesized_from_simple_finals() {
    let written: Vec<Stroke> = strokes(&A_TO_G).into_iter().filter(|s| !is_compound_final(s)).collect();
    let rules = Rules { reuse_final: false, compound_final: true };
    let out = generate_with(&written, "테스트", 0, rules).unwrap();
    assert_eq!(out.report.derived.len(), 11 * 3);
    assert!(out.report.derived.iter().all(|(_, p)| matches!(p, SlotPath::Compound(..))));
    assert_eq!(out.report.mapped.len(), SYLLABLE_COUNT as usize);
    assert_eq!(validate(&out.ttf).unwrap().mapped.len(), SYLLABLE_COUNT as usize);
}

#[test]
fn compound_without_its_parts_stays_missing() {
    let vertical_s = |s: &Stroke| {
        let syl = Syllable::decompose(s.syllable).unwrap();
        s.role == Role::T && T_CHARS[syl.t as usize] == Some('ㅅ') && s.layout.vowel == VowelLayout::Vertical
    };
    let written: Vec<Stroke> =
        strokes(&A_TO_G).into_iter().filter(|s| !is_compound_final(s) && !vertical_s(s)).collect();
    let rules = Rules { reuse_final: false, compound_final: true };
    let out = generate_with(&written, "테스트", 0, rules).unwrap();
    // 세로 배치의 ㅅ과 ㅅ이 들어가는 겹받침 ㄳ·ㄽ·ㅄ이 빈다.
    assert_eq!(out.report.missing_slot_count, 4);
    assert_eq!(out.report.derived.len(), 11 * 3 - 3);
}
