//! `fixtures/ink/layouts_6.json`(가·고·과·각·국·곽·값)으로 획 → 컴포넌트 → 음절 composite → TTF 경로를 검사한다.

use font_core::{
    coverage::Rules,
    coverage::Slot,
    glyphs::{components, generate, role_fonts, GenerateError, MODEL},
    outline::{EmBox, Outline},
    ttf::{build_font, validate, FontSpec, GlyphShape, GlyphSpec, TtfError, BASE_VERSION},
};
use ink_contract::{Role, Stroke};

mod common;
use write_fonts::{
    read::{tables::glyf::Glyph, FontRef, TableProvider},
    types::{GlyphId, NameId},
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
    // 초성 6 + 중성 6 + 종성 4. 가·각·값이 초성 그룹(ㅏ 묶음)의 받침 없음·받침 있음을, 고·과·곽·국이 ㅗㅛ·ㅘ류·ㅜㅠ 묶음을 쓴다.
    assert_eq!(out.report.components.len(), 6 + 6 + 4);
    assert_eq!(out.report.missing_slot_count, 351 - 16);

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
    // 초성 6그룹: 같은 배치(가로·섞임)라도 ㅗ(고)와 ㅘ(과)는 다른 모음 묶음이라 받침 없는 초성 컴포넌트를 공유하지 않는다.
    assert_ne!(go[0], gwa[0]);
    // 같은 묶음의 모음(ㅏ)은 받침 없는 초성을 공유하고, 받침 유무가 같은 음절끼리(각·값)도 받침 있는 초성을 공유한다.
    let (gap, gak2) = (component_gids(&ttf, '값'), component_gids(&ttf, '각'));
    assert_eq!(gap[0], gak2[0]);
}

#[test]
fn shared_slot_uses_the_most_recent_sample() {
    let out = generate(&fixture_strokes(), "테스트", 0).unwrap();
    let source = |slot: &str| {
        out.report.components.iter().find(|(s, _)| s.to_string() == slot).map(|(_, id)| id.as_str()).unwrap()
    };
    // 초성 묶음이 다른 고(U+ACE0)와 과(U+ACFC)는 각자 자기 묶음의 초성이다.
    assert_eq!(source("초성 ㄱ(ㅘㅙㅚㅢ·받침 없음)"), "sample-ACFC");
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
    Outline::polygon(&[vec![(100.0, 0.0), (100.0, 500.0), (500.0, 500.0), (500.0, 0.0)]])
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
    let many = || {
        let contours: Vec<_> = (0..5000)
            .map(|i| {
                let x = (i % 100) as f64 * 8.0;
                let y = (i / 100) as f64 * 8.0;
                vec![(x, y), (x, y + 4.0), (x + 4.0, y + 4.0), (x + 4.0, y)]
            })
            .collect();
        Outline::polygon(&contours)
    };
    let base = || GlyphSpec { ch: None, advance: 1000, shape: GlyphShape::Simple(many()) };
    let composite = GlyphSpec { ch: Some('가'), advance: 1000, shape: GlyphShape::Composite(vec![0, 1, 2, 3]) };
    let result = build_font(&spec(vec![base(), base(), base(), base(), composite]));
    assert!(matches!(result, Err(TtfError::TooLarge(_))), "{:?}", result.err());
}

/// 실제 입력처럼 점이 촘촘한 획. 칸 너비의 0.3%마다 한 점, 좌표마다 ±`noise`(칸 너비 비율) 의사 난수 흔들림.
fn dense_strokes(noise: f64) -> Vec<Stroke> {
    let mut seed = 1u32;
    let mut jitter = move || {
        seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        ((seed >> 8) as f64 / (1u32 << 24) as f64 * 2.0 - 1.0) * noise
    };
    let mut strokes = fixture_strokes();
    for s in &mut strokes {
        let mut dense = vec![s.samples[0]];
        for w in s.samples.windows(2) {
            let (a, b) = (&w[0], &w[1]);
            let n = ((b.x - a.x).hypot(b.y - a.y) / 0.003).ceil().max(1.0) as usize;
            dense.extend((1..=n).map(|i| {
                let t = i as f64 / n as f64;
                let mut p = *b;
                p.x = a.x + (b.x - a.x) * t + jitter();
                p.y = a.y + (b.y - a.y) * t + jitter();
                p
            }));
        }
        s.samples = dense;
    }
    strokes
}

fn simple_points(ttf: &[u8], gid: u32) -> usize {
    let font = FontRef::new(ttf).unwrap();
    match font.loca(None).unwrap().get_glyf(GlyphId::new(gid), &font.glyf().unwrap()).unwrap() {
        Some(Glyph::Simple(g)) => g.num_points(),
        _ => 0,
    }
}

/// 일직선 위 촘촘한 점은 단순화로 사라져 성긴 입력과 같은 글리프가 된다.
#[test]
fn clean_dense_input_collapses() {
    let sparse = generate(&fixture_strokes(), "테스트", 0).unwrap().ttf;
    let dense = generate(&dense_strokes(0.0), "테스트", 0).unwrap().ttf;
    assert_eq!(dense, sparse);
}

/// 단순화 허용 오차(1 unit)보다 큰 떨림은 모양으로 남아 점 수가 늘어난다. 실기기 떨림은 아직 모르므로 비관적 떨림
/// ±1.5 unit에서의 회귀 관문으로만 쓴다(점 수 한도가 아님). 실측(2026-09-24): 최대 음절 값 2,662점,
/// 최대 단순 글리프 1,523점, 33,576B. composite 점 수가 u16(65,535)을 넘으면 생성이 실패하므로 그 여유를 본다.
#[test]
fn noisy_input_stays_far_below_glyph_limits() {
    let ttf = generate(&dense_strokes(0.0015), "테스트", 0).unwrap().ttf;
    let worst = "가각값고과곽국"
        .chars()
        .map(|ch| component_gids(&ttf, ch).iter().map(|&g| simple_points(&ttf, g)).sum::<usize>())
        .max();
    assert!(worst.unwrap() <= 6000, "{worst:?}");
    assert!(ttf.len() <= 70_000, "{}B", ttf.len());
}

/// 초성 컴포넌트는 (초성, 모음 묶음, 받침 유무)마다 하나다. 표본 목록 전체를 써서 11,172자 안의 음절이 어느 컴포넌트를 참조하는지 본다.
#[test]
fn initial_component_is_shared_only_within_a_vowel_group() {
    use font_core::coverage::sample_groups;
    let groups = sample_groups();
    let ids: Vec<char> = groups.iter().map(|g| g.id).collect();
    let strokes = common::sample_strokes(&ids, |s, role, t| {
        common::regions_by_initial_group(s, role).into_iter().map(|rect| common::z(t, rect)).collect()
    });
    let out = generate(&strokes, "테스트", 0).unwrap();
    let initial = |c: char| component_gids(&out.ttf, c)[0];
    // 같은 묶음{ㅏㅐㅑㅒㅓㅔㅕㅖㅣ}의 모음은 받침 없는 초성을 공유한다.
    assert_eq!(initial('가'), initial('거'));
    assert_eq!(initial('가'), initial('개'));
    // 다른 묶음(ㅗㅛ | ㅜㅠ | ㅡ)은 서로 다르고 ㅏ 묶음과도 다르다.
    let others = [initial('고'), initial('구'), initial('그'), initial('가')];
    for (i, a) in others.iter().enumerate() {
        for b in &others[i + 1..] {
            assert_ne!(a, b);
        }
    }
    // 같은 묶음이어도 받침 유무가 다르면 다른 컴포넌트다.
    assert_ne!(initial('가'), initial('각'));
    // ㅗ와 ㅛ는 같은 묶음이라 공유한다.
    assert_eq!(initial('고'), initial('교'));
}

#[test]
fn role_fonts_split_each_syllable_into_its_roles_and_stack_to_the_whole_glyph() {
    let strokes = fixture_strokes();
    let whole = generate(&strokes, "테스트", 0).unwrap();
    let chars = ['가', '각', '값'];
    let fonts = role_fonts(components(&strokes, MODEL, EmBox::DEFAULT), &[], Rules::NONE, &chars, 0).unwrap();
    assert_eq!(fonts.len(), 3);
    for (role, ttf) in fonts.iter().enumerate() {
        let v = validate(ttf).unwrap();
        // 받침이 없는 `가`는 종성 폰트에 없다. 나머지는 모두 있다.
        let want: Vec<char> = if role == 2 { vec!['각', '값'] } else { chars.to_vec() };
        let mut got = v.mapped.clone();
        got.sort();
        let mut want = want;
        want.sort();
        assert_eq!(got, want, "역할 {role}");
    }
    // 세 폰트가 각각 참조한 컴포넌트 수를 합치면 합성 글리프가 참조한 수와 같다.
    for ch in chars {
        let parts: usize = fonts
            .iter()
            .filter(|f| validate(f).unwrap().mapped.contains(&ch))
            .map(|f| component_gids(f, ch).len())
            .sum();
        assert_eq!(parts, component_gids(&whole.ttf, ch).len(), "{ch}");
    }
}
