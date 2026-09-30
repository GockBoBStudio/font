//! `coverage::affected`: 글자 고치기가 영향을 주는 음절.

/// 다시 쓰면 바뀌는 음절 = 슬롯을 하나라도 공유하는 다른 음절. 슬롯 정의를 직접 세어 맞춘다.
#[test]
fn affected_are_exactly_syllables_sharing_a_slot() {
    use font_core::{
        coverage::{affected, slots},
        glyphs::MODEL,
        jamo::Syllable,
    };
    for cp in ['가', '각', '과', '값', '힣'] {
        let target = Syllable::decompose(cp as u32).unwrap();
        let mine = slots(target, MODEL);
        let got = affected(target, MODEL);
        assert!(!got.contains(&target));
        let expected =
            Syllable::all().filter(|&s| s != target && slots(s, MODEL).iter().any(|x| mine.contains(x))).count();
        assert_eq!(got.len(), expected, "{cp}");
        assert!(got.windows(2).all(|w| w[0].codepoint() < w[1].codepoint()));
    }
}
