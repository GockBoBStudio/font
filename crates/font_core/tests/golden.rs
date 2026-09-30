//! `scripts/build_sample_list.py`(오라클)가 만든 `fixtures/jamo/golden.json`과 비교한다.
//! 오라클을 바꾸면 `python3 scripts/gen_jamo_fixtures.py`로 다시 만든다.

use std::{collections::BTreeSet, fmt::Write as _, path::PathBuf};

use font_core::{
    coverage::{covered, sample_groups, universe, FinalModel, Slot},
    jamo::{vowel_layout, Syllable, L_CHARS, SYLLABLE_COUNT, T_CHARS, V_CHARS},
};
use ink_contract::VowelLayout;
use serde::Deserialize;
use sha2::{Digest, Sha256};

#[derive(Deserialize)]
struct Golden {
    l_chars: String,
    v_chars: String,
    t_chars: Vec<String>,
    vowel_layout: Vec<String>,
    decomposition_sha256: String,
    sample_groups: Vec<GoldenGroup>,
    universe_per_layout: Vec<String>,
    universe_shared: Vec<String>,
}

#[derive(Deserialize)]
struct GoldenGroup {
    id: String,
    syllables: String,
}

fn golden() -> Golden {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../fixtures/jamo/golden.json");
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
}

fn layout_name(v: VowelLayout) -> &'static str {
    match v {
        VowelLayout::Vertical => "vertical",
        VowelLayout::Horizontal => "horizontal",
        VowelLayout::Mixed => "mixed",
    }
}

fn slot_key(s: &Slot) -> String {
    match *s {
        Slot::Initial { l, group } => format!("L:{l}:g{}:{}", group.vowel_group, group.has_final as u8),
        Slot::Medial { v, has_final } => format!("V:{v}:{}", has_final as u8),
        Slot::Final { t, layout: None } => format!("T:{t}:shared"),
        Slot::Final { t, layout: Some(l) } => format!("T:{t}:{}", layout_name(l)),
    }
}

fn keys(slots: &BTreeSet<Slot>) -> Vec<String> {
    let mut v: Vec<String> = slots.iter().map(slot_key).collect();
    v.sort();
    v
}

#[test]
fn jamo_tables_match_oracle() {
    let g = golden();
    assert_eq!(L_CHARS.iter().collect::<String>(), g.l_chars);
    assert_eq!(V_CHARS.iter().collect::<String>(), g.v_chars);
    let t: Vec<String> = T_CHARS.iter().map(|c| c.map(String::from).unwrap_or_default()).collect();
    assert_eq!(t, g.t_chars);
    let layouts: Vec<&str> = (0..21).map(|v| layout_name(vowel_layout(v))).collect();
    assert_eq!(layouts, g.vowel_layout);
}

/// 11,172자 분해 결과 전체를 해시로 비교하고, 분해→조합 왕복을 확인한다.
#[test]
fn decomposition_roundtrip_all_syllables() {
    let g = golden();
    let mut text = String::new();
    let mut count = 0;
    for s in Syllable::all() {
        writeln!(text, "{:04X}:{},{},{}", s.codepoint(), s.l, s.v, s.t).unwrap();
        assert_eq!(Syllable::decompose(s.codepoint()), Some(s));
        assert_eq!(Syllable::new(s.l, s.v, s.t).unwrap().codepoint(), s.codepoint());
        count += 1;
    }
    assert_eq!(count, SYLLABLE_COUNT);
    assert_eq!(sha256_hex(text.as_bytes()), g.decomposition_sha256);
    assert_eq!(Syllable::decompose(0xABFF), None);
    assert_eq!(Syllable::decompose(0xD7A4), None);
}

#[test]
fn six_layouts_cover_all_syllables() {
    let layouts: BTreeSet<_> = Syllable::all().map(|s| (s.layout().vowel, s.layout().has_final)).collect();
    assert_eq!(layouts.len(), 6);
}

#[test]
fn universe_matches_oracle() {
    let g = golden();
    let per_layout = universe(FinalModel::PerLayout);
    let shared = universe(FinalModel::Shared);
    // 초성 228(묶음 6 × 받침 유무 2 × 19) + 중성 42 + 종성 81(27 × 3배치). 종성 공유는 27.
    assert_eq!(per_layout.len(), 351);
    assert_eq!(shared.len(), 297);
    assert_eq!(keys(&per_layout), g.universe_per_layout);
    assert_eq!(keys(&shared), g.universe_shared);
}

#[test]
fn sample_groups_match_oracle_and_cover() {
    let g = golden();
    let groups = sample_groups();
    let actual: Vec<(String, String)> =
        groups.iter().map(|gr| (gr.id.to_string(), gr.syllables.iter().map(|s| s.to_char()).collect())).collect();
    let expected: Vec<(String, String)> =
        g.sample_groups.iter().map(|gr| (gr.id.clone(), gr.syllables.clone())).collect();
    assert_eq!(actual, expected);

    let base: Vec<Syllable> = groups.iter().filter(|g| !g.supplementary).flat_map(|g| g.syllables.clone()).collect();
    let all: Vec<Syllable> = groups.iter().flat_map(|g| g.syllables.clone()).collect();
    assert_eq!((base.len(), all.len()), (228, 236));
    assert_eq!(covered(&all, FinalModel::PerLayout), universe(FinalModel::PerLayout));
    assert_eq!(covered(&base, FinalModel::Shared), universe(FinalModel::Shared));
    assert_eq!(universe(FinalModel::PerLayout).difference(&covered(&base, FinalModel::PerLayout)).count(), 8);
}

fn sha256_hex(data: &[u8]) -> String {
    Sha256::digest(data).iter().map(|b| format!("{b:02x}")).collect()
}
