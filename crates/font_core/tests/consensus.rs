//! 일치도(`font_core::consensus`)가 파이썬 원본(`ml/handwriting/pq_slot_lib.py`)과 같은 점수·중앙값을 내는지.
//! 기준 데이터: `python3 scripts/gen_agree_fixtures.py`(`fixtures/split/agree_golden.json`).

use font_core::consensus::agreement;
use serde_json::Value;

fn golden() -> Value {
    let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../fixtures/split/agree_golden.json");
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
}

/// 파이썬 `packbits(bitorder="little")`의 역: 픽셀 i는 바이트 i/8의 i%8번째 비트.
fn unpack(hex: &str, n: usize) -> Vec<bool> {
    let bytes: Vec<u8> = (0..hex.len() / 2).map(|i| u8::from_str_radix(&hex[2 * i..2 * i + 2], 16).unwrap()).collect();
    (0..n).map(|i| bytes[i / 8] >> (i % 8) & 1 == 1).collect()
}

#[test]
fn matches_python_agreement_and_medoid() {
    let g = golden();
    let size = g["size"].as_u64().unwrap() as usize;
    let dilate = g["dilate"].as_u64().unwrap() as usize;
    let cases = g["cases"].as_array().unwrap();
    assert!(cases.len() >= 10);
    let mut worst = 0f64;
    for c in cases {
        let pieces: Vec<Vec<bool>> =
            c["pieces"].as_array().unwrap().iter().map(|p| unpack(p.as_str().unwrap(), size * size)).collect();
        for (tag, it) in [("raw", 0), ("dil", dilate)] {
            let want = &c[tag];
            let got = agreement(&pieces, size, it).unwrap_or_else(|| panic!("{} {} 일치도 없음", c["font"], c["slot"]));
            let name = format!("{} {} {tag}", c["font"], c["slot"]);
            assert_eq!(got.medoid as u64, want["medoid"].as_u64().unwrap(), "{name} 중앙값");
            for (i, w) in want["per"].as_array().unwrap().iter().enumerate() {
                worst = worst.max((got.per[i] - w.as_f64().unwrap()).abs());
            }
            worst = worst.max((got.score - want["score"].as_f64().unwrap()).abs());
        }
    }
    assert!(worst < 1e-9, "점수 최대 차이 {worst}");
}
