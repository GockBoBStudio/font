//! `fixtures/ink/layouts_6.json`(가·고·과·각·국·곽·값)으로 획 → 컴포넌트 → 음절 composite → TTF 경로를 검사한다.

use font_core::{
    coverage::Slot,
    glyphs::{generate, GenerateError},
    outline::{EmBox, Outline},
    ttf::{build_font, validate, FontSpec, GlyphShape, GlyphSpec, TtfError, BASE_VERSION},
};
use ink_contract::{Role, Stroke};
use write_fonts::{
    read::{tables::glyf::Glyph, FontRef, TableProvider},
    types::NameId,
};

fn fixture_strokes() -> Vec<Stroke> {
    ink_contract::fixtures::strokes("layouts_6.json")
}

/// 음절 글리프가 참조하는 컴포넌트 gid 목록.
fn component_gids(bytes: &[u8], ch: char) -> Vec<u32> {
    let font = FontRef::new(bytes).unwrap();
    let gid = font.cmap().unwrap().map_codepoint(ch).unwrap_or_else(|| panic!("{ch} 매핑 없음"));
    match font.loca(None).unwrap().get_glyf(gid, &font.glyf().unwrap()).unwrap() {
        Some(Glyph::Composite(g)) => g.components().map(|c| u32::from(c.glyph.to_u16())).collect(),
        _ => panic!("{ch}: composite가 아님"),
    }
}

#[test]
fn fixture_maps_exactly_the_written_syllables() {
    let out = generate(&fixture_strokes(), "테스트", 0).unwrap();
    // 수집한 슬롯만으로 만들 수 있는 미작성 음절은 없다: 초성이 ㄱ뿐이고 중성·종성 조합도 작성한 것뿐이다.
    assert_eq!(out.report.mapped.iter().collect::<String>(), "가각값고과곽국");
    assert!(out.report.written_unmapped.is_empty());
    assert_eq!(out.report.components.len(), 4 + 6 + 4);
    assert_eq!(out.report.missing_slot_count, 199 - 14);

    let checked = validate(&out.ttf).unwrap();
    assert_eq!((checked.mapped, checked.composites), (out.report.mapped.clone(), 7));
    assert_eq!(component_gids(&out.ttf, '가').len(), 2);
    assert_eq!(component_gids(&out.ttf, '값').len(), 3);
}

#[test]
fn components_are_keyed_by_role_and_shape() {
    let ttf = generate(&fixture_strokes(), "테스트", 0).unwrap().ttf;
    let (ga, gak, go, gwa) = (
        component_gids(&ttf, '가'),
        component_gids(&ttf, '각'),
        component_gids(&ttf, '고'),
        component_gids(&ttf, '과'),
    );
    // 초성 ㄱ은 받침 유무로 형태 그룹이 갈린다.
    assert_ne!(ga[0], gak[0]);
    // 같은 ㄱ이라도 초성과 종성은 다른 컴포넌트다.
    assert_ne!(gak[0], gak[2]);
    // 4그룹 가설: 가로(고)·섞임(과) 받침 없는 초성은 한 컴포넌트를 공유한다.
    assert_eq!(go[0], gwa[0]);
}

#[test]
fn shared_slot_uses_the_most_recent_sample() {
    let out = generate(&fixture_strokes(), "테스트", 0).unwrap();
    let source = |slot: &str| {
        out.report.components.iter().find(|(s, _)| s.to_string() == slot).map(|(_, id)| id.as_str()).unwrap()
    };
    // 고(U+ACE0) 다음에 과(U+ACFC)를 작성했다.
    assert_eq!(source("초성 ㄱ(가로·섞임·받침 없음)"), "sample-ACFC");
    // 각(U+AC01) 다음에 값(U+AC12)을 작성했다.
    assert_eq!(source("중성 ㅏ(받침)"), "sample-AC12");
}

#[test]
fn syllable_with_missing_slot_is_reported_not_mapped() {
    let strokes: Vec<Stroke> =
        fixture_strokes().into_iter().filter(|s| !(s.syllable == '국' as u32 && s.role == Role::V)).collect();
    let out = generate(&strokes, "테스트", 0).unwrap();
    assert!(!out.report.mapped.contains(&'국'));
    assert_eq!(out.report.written_unmapped.len(), 1);
    let (ch, missing) = &out.report.written_unmapped[0];
    assert_eq!(*ch, '국');
    assert_eq!(missing.iter().map(Slot::to_string).collect::<Vec<_>>(), ["중성 ㅜ(받침)"]);

    let font = FontRef::new(&out.ttf).unwrap();
    assert!(font.cmap().unwrap().map_codepoint('국').is_none());
}

#[test]
fn nothing_to_map_is_an_error() {
    assert!(matches!(generate(&[], "테스트", 0), Err(GenerateError::NothingToMap)));
}

fn spec(glyphs: Vec<GlyphSpec>) -> FontSpec {
    FontSpec { family: "Test".into(), version: BASE_VERSION.into(), em: EmBox::DEFAULT, glyphs }
}

fn square() -> Outline {
    Outline { contours: vec![vec![(100.0, 0.0), (100.0, 500.0), (500.0, 500.0), (500.0, 0.0)]] }
}

#[test]
fn composite_must_reference_a_simple_glyph() {
    let composite = |refs| GlyphSpec { ch: Some('가'), advance: 1000, shape: GlyphShape::Composite(refs) };
    let base = || GlyphSpec { ch: None, advance: 1000, shape: GlyphShape::Simple(square()) };
    let empty = GlyphSpec { ch: None, advance: 1000, shape: GlyphShape::Simple(Outline::default()) };

    assert!(build_font(&spec(vec![base(), composite(vec![0])])).is_ok());
    for glyphs in [
        vec![base(), composite(vec![5])],
        vec![empty, composite(vec![0])],
        vec![base(), composite(vec![])],
        vec![base(), composite(vec![1])],
    ] {
        assert!(matches!(build_font(&spec(glyphs)), Err(TtfError::Component(_))));
    }
}

#[test]
fn validate_rejects_mapped_empty_glyph() {
    let bytes = build_font(&spec(vec![GlyphSpec {
        ch: Some('나'),
        advance: 1000,
        shape: GlyphShape::Simple(Outline::default()),
    }]))
    .unwrap();
    assert!(matches!(validate(&bytes), Err(TtfError::Invalid(_))));
}

#[test]
fn korean_family_gets_distinct_ascii_postscript_name() {
    let ps_name =
        |family: &str| name_string(&generate(&fixture_strokes(), family, 0).unwrap().ttf, NameId::POSTSCRIPT_NAME);
    let (a, b) = (ps_name("프로토타입"), ps_name("테스트"));
    assert!(a.is_ascii() && a.starts_with("Font") && a.ends_with("-Regular"), "{a}");
    assert_ne!(a, b);
    assert_eq!(ps_name("My Hand 1"), "MyHand1-Regular");
}

#[test]
fn revision_goes_into_version_and_unique_id() {
    let ttf = generate(&fixture_strokes(), "테스트", 32).unwrap().ttf;
    assert_eq!(validate(&ttf).unwrap().version, "Version 0.001;r32");
    assert!(name_string(&ttf, NameId::UNIQUE_ID).starts_with("Version 0.001;r32;"));
}

fn name_string(ttf: &[u8], id: NameId) -> String {
    let font = FontRef::new(ttf).unwrap();
    let name = font.name().unwrap();
    let record = name.name_record().iter().find(|r| r.name_id() == id).unwrap();
    record.string(name.string_data()).unwrap().to_string()
}

/// 컴포넌트 하나하나는 한도 안이어도 합치면 u16을 넘는 composite는 거부한다(래핑된 maxp 방지).
#[test]
fn composite_exceeding_point_limit_is_rejected() {
    // 윤곽 5,000개 × 4점 = 20,000점. 네 개를 합치면 80,000점.
    let many = || Outline {
        contours: (0..5000)
            .map(|i| {
                let x = (i % 100) as f64 * 8.0;
                let y = (i / 100) as f64 * 8.0;
                vec![(x, y), (x, y + 4.0), (x + 4.0, y + 4.0), (x + 4.0, y)]
            })
            .collect(),
    };
    let base = || GlyphSpec { ch: None, advance: 1000, shape: GlyphShape::Simple(many()) };
    let composite = GlyphSpec { ch: Some('가'), advance: 1000, shape: GlyphShape::Composite(vec![0, 1, 2, 3]) };
    let result = build_font(&spec(vec![base(), base(), base(), base(), composite]));
    assert!(matches!(result, Err(TtfError::TooLarge(_))), "{:?}", result.err());
}
