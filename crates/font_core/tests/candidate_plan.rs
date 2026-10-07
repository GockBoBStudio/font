//! `coverage::candidate_plan`: 빠진 슬롯을 덮는 후보 음절 고르기.

use std::collections::BTreeSet;

use font_core::{
    coverage::{ai_reference_samples, candidate_plan, covered, universe, Slot},
    glyphs::MODEL,
    jamo::Syllable,
    split::role_layout,
};

fn missing() -> BTreeSet<Slot> {
    universe(MODEL).difference(&covered(&ai_reference_samples(), MODEL)).copied().collect()
}

fn pool() -> Vec<Syllable> {
    Syllable::all().filter(|s| role_layout(s.to_char()).is_some()).collect()
}

#[test]
fn baseline_is_272_missing_slots() {
    let m = missing();
    let n = |f: fn(&Slot) -> bool| m.iter().filter(|s| f(s)).count();
    assert_eq!(m.len(), 272);
    assert_eq!(n(|s| matches!(s, Slot::Initial { .. })), 199);
    assert_eq!(n(|s| matches!(s, Slot::Medial { .. })), 21);
    assert_eq!(n(|s| matches!(s, Slot::Final { .. })), 52);
}

#[test]
fn one_candidate_covers_every_missing_slot() {
    let m = missing();
    let plan = candidate_plan(&m, 1, &[pool()], MODEL);
    assert!(plan.short.is_empty(), "{:?}", plan.short);
    assert_eq!(plan.per_slot.keys().copied().collect::<BTreeSet<_>>(), m);
    assert!(plan.per_slot.values().all(|c| c.len() == 1));
    assert!(plan.syllables.len() < m.len());
}

#[test]
fn candidates_hold_their_slot_and_stay_in_pool() {
    let m = missing();
    let p = pool();
    let plan = candidate_plan(&m, 3, std::slice::from_ref(&p), MODEL);
    for (slot, cands) in &plan.per_slot {
        // 슬롯을 가진 음절이 3개보다 적으면(예: 초성 ㄱ의 ㅗㅛ·받침 없음은 고·교뿐) 있는 만큼이고 `short`에 든다.
        let available = p.iter().filter(|s| font_core::coverage::slots(**s, MODEL).contains(slot)).count();
        assert_eq!(cands.len(), available.min(3), "{slot}");
        assert_eq!(plan.short.contains(slot), available < 3, "{slot}");
        let unique: BTreeSet<u32> = cands.iter().map(|s| s.codepoint()).collect();
        assert_eq!(unique.len(), cands.len());
        for c in cands {
            assert!(font_core::coverage::slots(*c, MODEL).contains(slot));
            assert!(p.contains(c));
        }
    }
}

#[test]
fn directly_written_slots_are_not_planned() {
    let direct = covered(&ai_reference_samples(), MODEL);
    let plan = candidate_plan(&missing(), 1, &[pool()], MODEL);
    assert!(plan.per_slot.keys().all(|s| !direct.contains(s)));
}

#[test]
fn deterministic_and_pool_order_matters() {
    let m = missing();
    let (a, b) = (candidate_plan(&m, 2, &[pool()], MODEL), candidate_plan(&m, 2, &[pool()], MODEL));
    assert_eq!(a, b);
    // 앞 풀이 덮는 슬롯은 앞 풀 음절만 쓴다.
    let head: Vec<Syllable> = pool().into_iter().take(500).collect();
    let plan = candidate_plan(&m, 1, &[head.clone(), pool()], MODEL);
    assert!(plan.short.is_empty());
    let from_head = plan.syllables.iter().take_while(|s| head.contains(s)).count();
    assert!(from_head > 0 && plan.syllables[..from_head].iter().all(|s| head.contains(s)));
}

#[test]
fn pool_shortage_is_reported() {
    let m = missing();
    let tiny: Vec<Syllable> = pool().into_iter().take(20).collect();
    let plan = candidate_plan(&m, 1, &[tiny], MODEL);
    assert!(!plan.short.is_empty());
    assert!(plan.short.iter().all(|s| plan.per_slot[s].is_empty()));
}

/// 초성 출처가 묶음 중심에서 먼 모음(ㅢ)이면 같은 초성의 ㅘ 음절로 바꾼다. 바꾼 출처는 생성할 음절에 든다.
#[test]
fn far_initial_source_is_replaced_by_the_group_center() {
    use font_core::{
        coverage::{generation_plan, plan_sources},
        jamo::{InitialGroup, V_CHARS},
    };
    let written: Vec<Syllable> = "값같곬곶깎넋늪닫닭닻됩뗌략몃밟볘뺐뽈솩쐐앉않얘얾엌옳읊죡쮜춰츄퀭틔핀핥뭏"
        .chars()
        .map(|c| Syllable::decompose(c as u32).unwrap())
        .collect();
    let plan = generation_plan(&covered(&written, MODEL), &written);
    let sources = plan_sources(&plan);
    let wa = V_CHARS.iter().position(|&c| c == 'ㅘ').unwrap() as u8;
    let ssang_giyeok = font_core::jamo::L_CHARS.iter().position(|&c| c == 'ㄲ').unwrap() as u8;
    let group = InitialGroup::of(Syllable::new(ssang_giyeok, wa, 1).unwrap());
    let from = sources[&Slot::Initial { l: ssang_giyeok, group }];
    assert_eq!(from.v, wa, "ㄲ(ㅘㅙㅚㅢ·받침)의 출처가 ㅘ 음절이 아님: {}", from.to_char());
    assert!(from.has_final() && from.l == ssang_giyeok);
    assert!(plan.syllables.contains(&from));
    assert!(plan.per_slot.values().all(|c| c.len() == 1));
    // 출처가 ㅢ인 초성 슬롯은 남지 않는다.
    let wi = V_CHARS.iter().position(|&c| c == 'ㅢ').unwrap() as u8;
    assert!(sources.iter().all(|(slot, s)| !matches!(slot, Slot::Initial { .. }) || s.v != wi));
}
