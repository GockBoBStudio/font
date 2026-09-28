//! AI 생성 참고 36자(`coverage::AI_REFERENCES`)가 ML 쪽 목록과 같고 모든 자모를 덮는지.

use std::collections::BTreeSet;

use font_core::{
    coverage::{ai_reference_samples, AI_REFERENCES},
    guide::role_regions,
    jamo::{L_COUNT, T_COUNT, V_COUNT},
};

#[test]
fn matches_ml_split() {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../ml/splits/chars.json");
    let json: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
    let refs: String = json["ref"].as_array().unwrap().iter().map(|c| c.as_str().unwrap()).collect();
    assert_eq!(refs, AI_REFERENCES);
}

#[test]
fn covers_every_jamo() {
    let samples = ai_reference_samples();
    assert_eq!(samples.len(), 36);
    let l: BTreeSet<u8> = samples.iter().map(|s| s.l).collect();
    let v: BTreeSet<u8> = samples.iter().map(|s| s.v).collect();
    let t: BTreeSet<u8> = samples.iter().map(|s| s.t).collect();
    assert_eq!((l.len(), v.len(), t.len()), (L_COUNT as usize, V_COUNT as usize, T_COUNT as usize));
}

#[test]
fn every_reference_has_guide() {
    for s in ai_reference_samples() {
        assert!(role_regions(s.to_char()).is_some(), "{} 안내 없음: scripts/gen_guide.py 다시 실행", s.to_char());
    }
}
