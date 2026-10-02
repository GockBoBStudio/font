//! 기기 안 AI 생성 입력(`dm_input`)을 `fixtures/ink/layouts_6.json`(가·각·값·고·과·곽·국)을 쓴 그대로 그린 TTF로 검사한다.
//!
//! 기대값은 같은 TTF를 FreeType 2.13(freetype-py, `FT_LOAD_NO_HINTING`)으로 Pillow 9.5 `getsize`·`getoffset` 규칙대로
//! 잰 그림 상자·오프셋·잉크 상자다. 서버(Pillow 기본 로드)는 명령어 없는 TrueType를 자동 힌팅해 상자 끝이 1px 다를 수
//! 있으므로(ML_PLAN 「기기 안 생성」) 힌팅 없는 값과 맞춘다.

use font_core::{ai_font::written_font, dm_input};

fn fixture_ttf() -> Vec<u8> {
    written_font(&ink_contract::fixtures::strokes("layouts_6.json"), "Written", 0).unwrap()
}

#[test]
fn boxes_match_freetype_without_hinting() {
    // (음절, 그림 상자, 오프셋, 잉크 상자 x·y·너비·높이)
    let expected = [
        ('가', (256, 216), (0, 21), (20, 0, 203, 216)),
        ('각', (256, 234), (0, 8), (20, 0, 203, 234)),
        ('값', (256, 235), (0, 8), (20, 0, 211, 234)),
        ('고', (256, 192), (0, 34), (33, 0, 190, 152)),
        ('과', (256, 216), (0, 21), (20, 0, 211, 216)),
        ('곽', (256, 234), (0, 8), (20, 0, 211, 234)),
        ('국', (256, 226), (0, 16), (25, 0, 206, 226)),
    ];
    let got: Vec<_> =
        dm_input::debug_stages(&fixture_ttf()).unwrap().into_iter().map(|s| (s.ch, s.roi, s.offset, s.ink)).collect();
    assert_eq!(got, expected);
}

#[test]
fn placement_and_targets_follow_server_rules() {
    let input = dm_input::prepare(&fixture_ttf()).unwrap();
    let refs: String = input.refs.iter().map(|(ch, _)| *ch).collect();
    assert_eq!(refs, "가각값고과곽국");
    // 참고가 덮는 자모(초성 ㄱ, 중성 ㅏ·ㅗ·ㅘ·ㅜ, 종성 없음·ㄱ·ㅄ)만으로 참고가 못 덮은 슬롯을 덮는 최소 음절 계획(참고 글자는 빠진다)
    let targets: String = input.targets.iter().collect();
    assert_eq!(targets, "곲구괎");
    // 위 상자로 서버 `geometry`의 식을 손으로 계산한 값
    let p = input.placement;
    for (got, want) in [(p.x0, 88.169_642), (p.y0, 884.486_607), (p.sx, 6.256_104), (p.sy, 7.633_754)] {
        assert!((got - want).abs() < 1e-4, "{got} vs {want}");
    }
    assert!(input.refs.iter().all(|(_, px)| px.len() == dm_input::IMAGE_SIZE * dm_input::IMAGE_SIZE));
    let bytes = input.to_bytes();
    assert_eq!(bytes.len(), 4 + 7 * (4 + 128 * 128) + 16 + 4 + 3 * 4);
}

#[test]
fn smoke_font_has_one_reference_and_garbage_is_rejected() {
    assert!(matches!(dm_input::prepare(&font_core::ttf::smoke_font().unwrap()).map(|i| i.refs.len()), Ok(1)));
    assert!(dm_input::prepare(b"not a font").is_err());
}
