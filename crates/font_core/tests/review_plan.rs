//! 36자 → AI 생성 계획(202자) → 조각 → 검수 글자 → 다시 쓸 글자.

use std::collections::{BTreeMap, BTreeSet};

use font_core::{
    ai_font::{
        ai_pieces_plan, plan_seg_chars, review_chars, rewrite_chars, rewrite_chars_for_slots, GlyphImages, Placement,
    },
    coverage::{
        ai_reference_samples, covered, generation_plan, plan_sources, review_plan, slot_by_id, slot_id, slots,
        syllable_slot_ids, Slot,
    },
    glyphs::MODEL,
    jamo::Syllable,
};
use ink_contract::Stroke;

mod common;
use common::{regions, syllable_strokes, z};

const SIZE: usize = 128;

fn written() -> Vec<Stroke> {
    syllable_strokes(ai_reference_samples(), |s, r, t| regions(s, r).into_iter().map(|rect| z(t, rect)).collect())
}

fn plan() -> font_core::coverage::CandidatePlan {
    let refs = ai_reference_samples();
    generation_plan(&covered(&refs, MODEL), &refs)
}

fn syllable(c: char) -> Syllable {
    Syllable::decompose(c as u32).unwrap()
}

#[test]
fn generation_plan_covers_every_missing_slot_with_202_syllables() {
    let plan = plan();
    // 탐욕이 고른 201자에 초성 출처를 중심 모음으로 바꾼 ㄲ(ㅘ) 음절이 하나 더해진다(`avoid_far_initial_sources`).
    assert_eq!(plan.syllables.len(), 202);
    assert!(plan.short.is_empty(), "{:?}", plan.short);
    let refs = ai_reference_samples();
    let taken = covered(&refs, MODEL);
    let sources = plan_sources(&plan);
    // 쓴 36자가 덮지 못한 슬롯 272개 전부에 출처가 하나씩 있고, 쓴 슬롯은 계획에 없다.
    assert_eq!(sources.len(), 272);
    assert!(sources.keys().all(|s| !taken.contains(s)));
    // 출처 음절은 그 슬롯을 실제로 가진다. 만들 음절은 쓴 음절이 아니다.
    assert!(sources.iter().all(|(slot, from)| slots(*from, MODEL).contains(slot)));
    let written: BTreeSet<u32> = refs.iter().map(|s| s.codepoint()).collect();
    assert!(plan.syllables.iter().all(|s| !written.contains(&s.codepoint())));
}

#[test]
fn review_chars_cover_every_ai_slot_without_showing_the_source_glyph() {
    let plan = plan();
    let refs = ai_reference_samples();
    let review = review_plan(&plan, &refs);
    let sources = plan_sources(&plan);
    let made: BTreeSet<u32> = plan.syllables.iter().map(|s| s.codepoint()).collect();
    assert!(review.len() <= 210, "{}", review.len());
    assert!(review.windows(2).all(|w| w[0].codepoint() < w[1].codepoint()));

    let mut covered_slots: BTreeSet<Slot> = BTreeSet::new();
    let mut originals = 0;
    for &s in &review {
        let ai: Vec<Slot> = slots(s, MODEL).into_iter().filter(|x| sources.contains_key(x)).collect();
        covered_slots.extend(ai.iter().copied());
        if made.contains(&s.codepoint()) {
            // 다른 글자와 맞춰 덮을 수 없는 슬롯만 만든 음절 그대로 보인다(ㅡ 모음의 받침 없는 칸).
            originals += 1;
            assert_eq!(s.t, 0);
            continue;
        }
        let from: BTreeSet<u32> = ai.iter().map(|x| sources[x].codepoint()).collect();
        assert_eq!(from.len(), ai.len(), "{}: 조각 출처가 겹침", s.to_char());
    }
    assert_eq!(covered_slots.len(), sources.len());
    assert_eq!(originals, 19, "ㅡ 모음 받침 없는 음절(초성 19종)은 그 슬롯을 가진 음절이 만든 음절뿐이다");
}

#[test]
fn review_chars_do_not_pile_up_on_one_final() {
    // 받침 슬롯의 조각은 하나라서, 같은 받침이 든 글자가 많으면 같은 잘못된 받침을 여러 번 고르게 된다.
    let plan = plan();
    let review = review_plan(&plan, &ai_reference_samples());
    let mut by_slot: BTreeMap<Slot, usize> = BTreeMap::new();
    let mut by_final: BTreeMap<u8, usize> = BTreeMap::new();
    for s in review.iter().filter(|s| s.has_final()) {
        *by_final.entry(s.t).or_default() += 1;
        for slot in slots(*s, MODEL).into_iter().filter(|x| matches!(x, Slot::Final { .. })) {
            *by_slot.entry(slot).or_default() += 1;
        }
    }
    let (slot, n) = by_slot.iter().max_by_key(|(_, n)| **n).unwrap();
    assert!(*n <= 3, "{slot}가 검수 글자에 {n}번 나옴");
    let (t, n) = by_final.iter().max_by_key(|(_, n)| **n).unwrap();
    assert!(*n <= 6, "종성 {t}가 검수 글자에 {n}번 나옴");
}

#[test]
fn plan_pieces_come_from_the_planned_source_only() {
    let strokes = written();
    let plan = plan();
    let px: Vec<u8> = (0..SIZE * SIZE)
        .map(|i| if (50..70).contains(&(i % SIZE)) && (20..110).contains(&(i / SIZE)) { 0 } else { 255 })
        .collect();
    let all: Vec<char> = plan.syllables.iter().map(|s| s.to_char()).collect();
    let images = GlyphImages {
        size: SIZE,
        placement: Placement { x0: 0.0, y0: 900.0, sx: 7.0, sy: 7.0 },
        glyphs: all.iter().map(|&c| (c, px.clone())).collect(),
    };
    assert_eq!(plan_seg_chars(&images, &strokes), all);
    let masks: BTreeMap<char, Vec<u8>> = all.iter().map(|&c| (c, vec![0xFF; 3 * (SIZE * SIZE).div_ceil(8)])).collect();
    let res = ai_pieces_plan(&images, &strokes, &masks);
    let sources = plan_sources(&plan);
    assert_eq!(res.pieces.len() + res.ask.len(), sources.len());
    assert!(res.pieces.len() > 200, "{} {}", res.pieces.len(), res.ask.len());
    for p in &res.pieces {
        assert_eq!(p.source, sources[&p.slot].to_char().to_string());
    }
    // 모델 출력이 없으면 모든 슬롯을 비운다.
    let none = ai_pieces_plan(&images, &strokes, &BTreeMap::new());
    assert!(none.pieces.is_empty() && none.ask.len() == sources.len());
}

#[test]
fn touching_a_review_char_lists_the_syllables_behind_its_pieces() {
    let strokes = written();
    let plan = plan();
    let sources = plan_sources(&plan);
    let review = review_chars(&strokes);
    assert!(review.len() <= 210);
    let touched = review.iter().copied().find(|&c| !plan.syllables.iter().any(|s| s.to_char() == c)).unwrap();
    let list = rewrite_chars(&strokes, &[touched]);
    // 검수 글자의 슬롯마다 출처 하나(쓴 슬롯은 쓴 글자)가 목록에 있다.
    assert!(!list.is_empty() && list.len() <= 3);
    let written: Vec<char> = ai_reference_samples().iter().map(|s| s.to_char()).collect();
    for slot in slots(syllable(touched), MODEL) {
        // 쓴 슬롯은 그 슬롯을 가진 쓴 글자 중 하나가 목록에 있으면 된다(쓴 글자가 여럿이면 컴포넌트가 고른 표본이다).
        let ok = match sources.get(&slot) {
            Some(from) => list.contains(&from.to_char()),
            None => written.iter().any(|&c| slots(syllable(c), MODEL).contains(&slot) && list.contains(&c)),
        };
        assert!(ok, "{touched}의 {slot}: 출처가 목록에 없음 {list:?}");
    }
    // 목록은 코드 포인트 순이고 중복이 없다.
    assert!(list.windows(2).all(|w| w[0] < w[1]));
    // 아무것도 안 고르면 다시 쓸 글자도 없다.
    assert!(rewrite_chars(&strokes, &[]).is_empty());
}

#[test]
fn slot_ids_round_trip_and_are_shared_between_syllables() {
    // 같은 받침 슬롯(ㄲ, 같은 배치)이면 글자가 달라도 번호가 같다. 글자마다 초·중·종성 순이고 받침이 없으면 종성이 없다.
    let a = syllable_slot_ids(syllable('갂'));
    let b = syllable_slot_ids(syllable('낚'));
    assert_eq!(a[2], b[2], "같은 ㄲ 슬롯");
    assert_ne!(a[0], b[0]);
    assert!(syllable_slot_ids(syllable('가'))[2].is_none());
    for slot in slots(syllable('갂'), MODEL) {
        assert_eq!(slot_by_id(slot_id(slot).unwrap()), Some(slot));
    }
}

#[test]
fn rewriting_one_slot_lists_only_its_source() {
    let strokes = written();
    let plan = plan();
    let sources = plan_sources(&plan);
    let review = review_chars(&strokes);
    // 초·중·종성 모두 AI 슬롯인 검수 글자를 찾는다.
    let target = review
        .iter()
        .copied()
        .find(|&c| slots(syllable(c), MODEL).iter().filter(|s| sources.contains_key(s)).count() == 3)
        .expect("AI 슬롯만 가진 글자");
    let whole = rewrite_chars(&strokes, &[target]);
    let ids = syllable_slot_ids(syllable(target));
    for role in 0..3 {
        let one = rewrite_chars_for_slots(&strokes, &[ids[role].unwrap()]);
        assert_eq!(one.len(), 1, "{target}의 {role}번 조각");
        assert!(whole.contains(&one[0]));
    }
    // 세 조각을 모두 고르면 글자 단위와 같다. 아무것도 안 고르면 비어 있다.
    let all: Vec<u32> = ids.iter().flatten().copied().collect();
    assert_eq!(rewrite_chars_for_slots(&strokes, &all), whole);
    assert!(rewrite_chars_for_slots(&strokes, &[]).is_empty());
}
