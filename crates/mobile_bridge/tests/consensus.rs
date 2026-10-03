//! 슬롯 판정(`judge_slots`)과 모델 입력(`seg_input`) 브리지 호출.

use mobile_bridge::{judge_slots, seg_input, SlotCandidates};

fn rect(size: usize, x0: usize, y0: usize, w: usize, h: usize) -> Vec<u8> {
    (0..size * size)
        .map(|i| u8::from((x0..x0 + w).contains(&(i % size)) && (y0..y0 + h).contains(&(i / size))))
        .collect()
}

#[test]
fn judge_slots_uses_agreeing_and_asks_for_the_rest() {
    let a = rect(64, 10, 10, 20, 30);
    let slots = vec![
        SlotCandidates { slot: "ㄱ".into(), size: 64, pieces: vec![a.clone(), a.clone(), a.clone()] },
        SlotCandidates { slot: "ㅏ".into(), size: 64, pieces: vec![a.clone()] },
        SlotCandidates { slot: "ㅗ".into(), size: 64, pieces: vec![a, vec![0; 64 * 64]] },
        SlotCandidates { slot: "ㅜ".into(), size: 64, pieces: vec![vec![0; 5], vec![0; 5]] },
    ];
    let v = judge_slots(slots, 0.9, 0);
    assert!(v[0].use_ai && v[0].medoid == Some(0) && v[0].score == Some(1.0));
    assert!(v[1..].iter().all(|x| !x.use_ai && x.medoid.is_none() && x.score.is_none()));
}

#[test]
fn seg_input_rejects_bad_sizes_and_non_syllables() {
    assert!(seg_input(vec![255; 10], 4, '가' as u32).is_none());
    assert!(seg_input(vec![0; 16], 4, 'a' as u32).is_none());
    let mut px = vec![255u8; 32 * 32];
    for y in 8..24 {
        px[y * 32 + 16] = 0;
    }
    let b = seg_input(px, 32, '가' as u32).unwrap();
    assert_eq!(b.len(), 4 * 32 * 32 * 4);
}
