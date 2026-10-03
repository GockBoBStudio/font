//! 분할 모델 판 조각 고르기(`ai_pieces_seg`): 후보가 서로 닮으면 쓰고, 안 닮으면 써 달라고 한다.

use std::collections::BTreeMap;

use font_core::ai_font::{
    ai_pieces_seg, decode_choices, encode_choices, pieces_from_choices, seg_plan, GlyphImages, Placement, SegConfig,
};
use font_core::consensus::Thresholds;

const SIZE: usize = 128;

fn images(chars: &[char]) -> GlyphImages {
    // 가운데 세로 막대 하나인 음절 이미지(0 검정)
    let px: Vec<u8> = (0..SIZE * SIZE)
        .map(|i| if (50..70).contains(&(i % SIZE)) && (20..110).contains(&(i / SIZE)) { 0 } else { 255 })
        .collect();
    GlyphImages {
        size: SIZE,
        placement: Placement { x0: 0.0, y0: 900.0, sx: 7.0, sy: 7.0 },
        glyphs: chars.iter().map(|&c| (c, px.clone())).collect(),
    }
}

fn cfg(slot_score: f64) -> SegConfig {
    SegConfig { k: 10, dilate: 0, thresholds: Thresholds { slot_score }, use_single: false }
}

fn full_masks(plan: &[char]) -> BTreeMap<char, Vec<u8>> {
    // 모델이 세 역할 모두 잉크 전체라고 답하면 후보끼리 완전히 같다.
    plan.iter().map(|c| (*c, vec![0xFF; 3 * (SIZE * SIZE).div_ceil(8)])).collect()
}

#[test]
fn agreeing_candidates_fill_slots_and_disagreeing_ones_ask() {
    let chars: Vec<char> = "가나다라마바사아자차카타파하".chars().collect();
    let imgs = images(&chars);
    let plan = seg_plan(&imgs, &[], 10);
    assert!(!plan.is_empty());
    let same = full_masks(&plan);
    let res = ai_pieces_seg(&imgs, &[], &same, cfg(0.9));
    assert!(!res.pieces.is_empty() && res.pieces.len() == res.chosen.len());
    assert!(res.pieces.iter().all(|p| !res.ask.contains(&p.slot)));
    let high = ai_pieces_seg(&imgs, &[], &same, cfg(1.5));
    assert!(high.pieces.is_empty() && !high.ask.is_empty());
    // 모델 출력이 없으면 후보가 없어 전부 써 달라고 한다.
    let none = ai_pieces_seg(&imgs, &[], &BTreeMap::new(), cfg(0.0));
    assert!(none.pieces.is_empty() && none.ask.len() == high.ask.len());
}

#[test]
fn kept_choices_rebuild_the_same_pieces_and_reject_stale_ones() {
    let chars: Vec<char> = "가나다라마바사아자차카타파하".chars().collect();
    let imgs = images(&chars);
    let res = ai_pieces_seg(&imgs, &[], &full_masks(&seg_plan(&imgs, &[], 10)), cfg(0.9));
    let bytes = encode_choices(7, SIZE, &res.chosen);
    assert_eq!(decode_choices(&bytes, 7, SIZE).unwrap(), res.chosen);
    assert!(decode_choices(&bytes, 8, SIZE).is_none(), "다른 응답의 보관본");
    assert!(decode_choices(&bytes[..bytes.len() - 1], 7, SIZE).is_none());
    // 같은 조각에서 같은 슬롯이 나온다. 버린 슬롯은 다시 채워지지 않는다.
    let again = pieces_from_choices(&imgs, &[], &res.chosen);
    assert_eq!(again.iter().map(|p| p.slot).collect::<Vec<_>>(), res.pieces.iter().map(|p| p.slot).collect::<Vec<_>>());
    assert!(again.iter().all(|p| !res.ask.contains(&p.slot)));
}

#[test]
fn single_candidate_slots_are_used_only_when_allowed() {
    // 후보가 하나인 슬롯은 일치도가 없다: 음절 하나만 있으면 모든 슬롯이 후보 1개다.
    let imgs = images(&['가']);
    let masks = full_masks(&seg_plan(&imgs, &[], 10));
    let off = ai_pieces_seg(&imgs, &[], &masks, cfg(0.0));
    assert!(off.pieces.is_empty() && !off.ask.is_empty());
    let on = ai_pieces_seg(&imgs, &[], &masks, SegConfig { use_single: true, ..cfg(0.0) });
    assert!(!on.pieces.is_empty() && on.ask.len() < off.ask.len());
}
