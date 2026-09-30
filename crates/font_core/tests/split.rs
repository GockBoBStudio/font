//! 떼기(`font_core::split`)가 파이썬 원본(`ml/handwriting/slot_split.py`)과 같은 조각·판정을 내는지.
//! 기준 데이터: `python3 scripts/gen_split_fixtures.py`(`fixtures/split/golden.json`).

use font_core::split::{split, INK, MIN_PIXELS, PURE, TOUCH};
use serde_json::Value;
use sha2::{Digest, Sha256};

fn golden() -> Value {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../fixtures/split/golden.json");
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
}

fn unhex(s: &str) -> Vec<u8> {
    (0..s.len() / 2).map(|i| u8::from_str_radix(&s[2 * i..2 * i + 2], 16).unwrap()).collect()
}

/// 파이썬 `packbits(bitorder="little")`와 같은 묶음: 픽셀 i는 바이트 i/8의 i%8번째 비트.
fn pack(mask: &[bool]) -> Vec<u8> {
    let mut out = vec![0u8; mask.len().div_ceil(8)];
    for (i, _) in mask.iter().enumerate().filter(|(_, &on)| on) {
        out[i / 8] |= 1 << (i % 8);
    }
    out
}

#[test]
fn constants_match_python() {
    let c = &golden()["constants"];
    assert_eq!(c["ink"], INK);
    assert_eq!(c["min_pixels"], MIN_PIXELS);
    assert_eq!(c["touch"], TOUCH);
    assert_eq!(c["pure"], PURE);
}

#[test]
fn matches_python_on_real_dm_font_output() {
    let g = golden();
    let size = g["size"].as_u64().unwrap() as usize;
    let cases = g["cases"].as_array().unwrap();
    assert!(cases.len() >= 40);
    let (mut clean_cases, mut broken_cases) = (0, 0);
    for case in cases {
        let ch = case["ch"].as_str().unwrap().chars().next().unwrap();
        let bits = unhex(case["ink"].as_str().unwrap());
        let pixels: Vec<u8> = (0..size * size).map(|i| if bits[i / 8] >> (i % 8) & 1 == 1 { 0 } else { 255 }).collect();
        let got = split(&pixels, size, ch).unwrap_or_else(|| panic!("{ch} 떼기 실패"));
        let clean: Vec<bool> = case["clean"].as_array().unwrap().iter().map(|v| v.as_bool().unwrap()).collect();
        assert_eq!(got.clean, clean, "{ch} 깔끔함");
        for (r, want) in case["pieces"].as_array().unwrap().iter().enumerate() {
            let count = got.pieces[r].iter().filter(|&&b| b).count();
            assert_eq!(count, want["count"].as_u64().unwrap() as usize, "{ch} 역할 {r} 픽셀 수");
            let sha = Sha256::digest(pack(&got.pieces[r]));
            let sha: String = sha.iter().map(|b| format!("{b:02x}")).collect();
            assert_eq!(sha, want["sha256"].as_str().unwrap(), "{ch} 역할 {r} 조각");
        }
        if clean.iter().all(|&c| c) {
            clean_cases += 1;
        } else {
            broken_cases += 1;
        }
    }
    // 기준 데이터가 깔끔한 것과 아닌 것을 모두 담는지(한쪽만이면 판정 규칙을 못 시험한다).
    assert!(clean_cases >= 10 && broken_cases >= 5, "{clean_cases} {broken_cases}");
}
