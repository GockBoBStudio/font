//! `ai_font::ai_pieces`: AI 음절 이미지에서 깔끔하게 떼진 역할만, 쓴 획이 없는 슬롯의 조각이 된다.
//! 이미지는 떼기 골든(`fixtures/split/golden.json`)의 실제 DM-Font 출력이다.

use font_core::{
    ai_font::{ai_pieces, GlyphImages, Placement},
    coverage::slots,
    glyphs::MODEL,
    jamo::Syllable,
};
use serde_json::Value;

pub fn golden_images() -> (GlyphImages, Vec<(char, Vec<bool>)>) {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../fixtures/split/golden.json");
    let g: Value = serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
    let size = g["size"].as_u64().unwrap() as usize;
    let (mut glyphs, mut clean) = (Vec::new(), Vec::new());
    for case in g["cases"].as_array().unwrap() {
        let ch = case["ch"].as_str().unwrap().chars().next().unwrap();
        let hex = case["ink"].as_str().unwrap();
        let bits: Vec<u8> =
            (0..hex.len() / 2).map(|i| u8::from_str_radix(&hex[2 * i..2 * i + 2], 16).unwrap()).collect();
        glyphs.push((ch, (0..size * size).map(|i| if bits[i / 8] >> (i % 8) & 1 == 1 { 0 } else { 255 }).collect()));
        clean.push((ch, case["clean"].as_array().unwrap().iter().map(|v| v.as_bool().unwrap()).collect()));
    }
    let placement = Placement { x0: 0.0, y0: 880.0, sx: 1000.0 / 128.0, sy: 1000.0 / 128.0 };
    (GlyphImages { size, placement, glyphs }, clean)
}

#[test]
fn only_clean_roles_become_pieces_and_first_candidate_wins() {
    let (images, clean) = golden_images();
    let pieces = ai_pieces(&images, &[]);
    assert!(!pieces.is_empty());
    // 슬롯마다 하나, 출처 음절의 그 역할은 깔끔했다.
    let mut seen = std::collections::BTreeSet::new();
    for p in &pieces {
        assert!(seen.insert(p.slot), "{:?} 중복", p.slot);
        let ch = p.source.chars().next().unwrap();
        let role = slots(Syllable::decompose(ch as u32).unwrap(), MODEL).iter().position(|s| *s == p.slot).unwrap();
        assert!(clean.iter().find(|(c, _)| *c == ch).unwrap().1[role], "{ch} 역할 {role}은 깔끔하지 않음");
        assert!(!p.outline.is_empty());
    }
    // 첫 후보 우선: 깔끔한 역할이 있는 첫 음절의 첫 깔끔한 슬롯은 그 음절이 채운다.
    let (first, flags) = clean.iter().find(|(_, f)| f.iter().any(|&c| c)).unwrap();
    let role = flags.iter().position(|&c| c).unwrap();
    let slot = slots(Syllable::decompose(*first as u32).unwrap(), MODEL)[role];
    assert_eq!(pieces.iter().find(|p| p.slot == slot).unwrap().source, first.to_string());
}
