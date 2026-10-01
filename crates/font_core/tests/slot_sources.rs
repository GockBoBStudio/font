//! 슬롯 출처 우선순위: 쓴 획이 있는 슬롯은 AI 조각이 덮지 않고, 빠진 슬롯만 AI 조각이 채운다.

use font_core::{
    coverage::{slots, Rules, Slot},
    glyphs::{generate, generate_with_ai, AiPiece, MODEL},
    jamo::Syllable,
    outline::Outline,
};
use ink_contract::Stroke;

fn fixture_strokes() -> Vec<Stroke> {
    ink_contract::fixtures::strokes("layouts_6.json")
}

fn slots_of(ch: char) -> Vec<Slot> {
    slots(Syllable::decompose(ch as u32).unwrap(), MODEL)
}

fn piece(slot: Slot, source: &str) -> AiPiece {
    let square = vec![(100.0, 100.0), (100.0, 400.0), (400.0, 400.0), (400.0, 100.0)];
    AiPiece { slot, outline: Outline::polygon(&[square]), source: source.to_owned() }
}

#[test]
fn written_slot_wins_over_ai_piece() {
    let written = slots_of('가');
    let out = generate_with_ai(&fixture_strokes(), &[piece(written[0], "AI")], "테스트", 0, Rules::NONE).unwrap();
    assert!(out.report.ai_slots.is_empty());
    let base = generate(&fixture_strokes(), "테스트", 0).unwrap();
    assert_eq!(out.ttf, base.ttf);
}

#[test]
fn ai_piece_fills_missing_slot_and_maps_new_syllable() {
    // '나'는 초성 ㄴ만 쓴 획에 없다(중성 ㅏ는 '가'에서 씀).
    let na = slots_of('나');
    assert!(!generate(&fixture_strokes(), "테스트", 0).unwrap().report.mapped.contains(&'나'));
    let out = generate_with_ai(&fixture_strokes(), &[piece(na[0], "나")], "테스트", 0, Rules::NONE).unwrap();
    assert!(out.report.mapped.contains(&'나'));
    assert_eq!(out.report.ai_slots, vec![(na[0], "나".to_owned())]);
    assert_eq!(out.report.components.len(), 16);
    assert_eq!(out.report.missing_slot_count, 351 - 17);
}

#[test]
fn first_piece_per_slot_wins_and_is_deterministic() {
    let slot = slots_of('나')[0];
    let ai = [piece(slot, "첫째"), piece(slot, "둘째")];
    let a = generate_with_ai(&fixture_strokes(), &ai, "테스트", 0, Rules::NONE).unwrap();
    let b = generate_with_ai(&fixture_strokes(), &ai, "테스트", 0, Rules::NONE).unwrap();
    assert_eq!(a.report.ai_slots, vec![(slot, "첫째".to_owned())]);
    assert_eq!(a.ttf, b.ttf);
}

#[test]
fn slot_without_an_ai_piece_is_listed_for_the_user_to_write() {
    // 「써 주세요」 화면은 새 목록 없이 보고서의 `supplement`(빈 슬롯을 덮는 더 쓸 글자)를 쓴다.
    // 분할 모델 판이 믿지 못해 버린 슬롯은 조각이 없는 슬롯과 같으므로 목록에 들어 있고, 조각이 채우면 빠진다.
    let slot = slots_of('나')[0];
    let listed = |ai: &[AiPiece]| {
        let out = generate_with_ai(&fixture_strokes(), ai, "테스트", 0, Rules::NONE).unwrap();
        out.report.supplement.iter().any(|q| q.slots.contains(&slot))
    };
    assert!(listed(&[]));
    assert!(!listed(&[piece(slot, "나")]));
}
