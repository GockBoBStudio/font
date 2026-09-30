//! 참고 36자(`coverage::AI_REFERENCES`)만으로 조합 엔진이 덮는 슬롯·글자 수(AI 없음, 초성 6그룹 기준). 합성 획이라 모양은 무의미하고,
//! 슬롯 수와 매핑 글자 수는 음절 분해만으로 정해지므로 실제 손글씨와 같다. 실제 저장소 수치는 `compose_coverage` 예제로 본다.

mod common;

use std::collections::BTreeSet;

use common::{regions, syllable_strokes, z};
use font_core::{
    coverage::{ai_reference_samples, slots, universe, Rules, Slot, SlotPath},
    glyphs::{generate_with, MODEL},
    jamo::Syllable,
};

fn reference_strokes() -> Vec<ink_contract::Stroke> {
    syllable_strokes(ai_reference_samples(), |s, role, t| regions(s, role).iter().map(|&r| z(t, r)).collect())
}

/// 36자가 직접 덮는 슬롯 수.
const DIRECT: usize = 79;
/// 초성 228 + 중성 42 + 종성 81.
const ALL: usize = 351;
const REUSE: Rules = Rules { reuse_final: true, compound_final: false };

#[test]
fn reference_36_covers_79_of_351_slots() {
    let expected: BTreeSet<Slot> = ai_reference_samples().into_iter().flat_map(|s| slots(s, MODEL)).collect();
    assert_eq!((expected.len(), universe(MODEL).len()), (DIRECT, ALL));

    let r = generate_with(&reference_strokes(), "T", 0, Rules::NONE).unwrap().report;
    assert_eq!(r.components.len(), DIRECT);
    assert!(r.derived.is_empty());
    assert_eq!(r.missing_slot_count, ALL - DIRECT);
    assert!(r.written_unmapped.is_empty());
}

#[test]
fn rules_off_maps_only_syllables_whose_slots_are_all_written() {
    let r = generate_with(&reference_strokes(), "T", 0, Rules::NONE).unwrap().report;
    let direct: BTreeSet<Slot> = r.components.iter().map(|&(s, _)| s).collect();
    let expected = Syllable::all().filter(|&s| slots(s, MODEL).iter().all(|x| direct.contains(x))).count();
    assert_eq!(r.mapped.len(), expected);
    assert_eq!(r.mapped.len(), 1628);
}

#[test]
fn reuse_fills_every_missing_final_but_no_initial_or_medial() {
    let r = generate_with(&reference_strokes(), "T", 0, REUSE).unwrap().report;
    assert_eq!(r.derived.len(), 52);
    assert!(r.derived.iter().all(|(slot, path)| matches!((slot, path), (Slot::Final { .. }, SlotPath::Reuse(_)))));
    // 남는 것은 초성 199 + 중성 21이고 모두 더 써야 한다.
    assert_eq!(r.missing_slot_count, 220);
    assert_eq!(r.mapped.len(), 2713);
}

#[test]
fn compound_alone_adds_little_without_written_compound_parts() {
    let compound = Rules { reuse_final: false, compound_final: true };
    let r = generate_with(&reference_strokes(), "T", 0, compound).unwrap().report;
    assert_eq!(r.derived.len(), 1);
    assert_eq!(r.mapped.len(), 1639);
    // 재사용을 함께 켜도 재사용이 합성보다 먼저라 재사용만 켠 것과 같다.
    let both =
        generate_with(&reference_strokes(), "T", 0, Rules { reuse_final: true, compound_final: true }).unwrap().report;
    let reuse = generate_with(&reference_strokes(), "T", 0, REUSE).unwrap().report;
    assert_eq!((both.derived, both.mapped), (reuse.derived, reuse.mapped));
}
