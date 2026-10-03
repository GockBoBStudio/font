//! 화면 비트맵(`ink_bitmap`)에서 만든 AI 입력·쓴 슬롯 윤곽이 획으로 만든 것과 같은 자리·같은 모양인지 본다.
//! 비트맵은 `fixtures/ink/layouts_6.json`(가·각·값·고·과·곽·국)의 획 중심선에 원을 찍어 그린다(`ink_bitmap::draw_role_bitmaps`, Ink 렌더러의 둥근 끝 획과 같다).

use font_core::{
    ai_font::written_font,
    coverage::Rules,
    dm_input,
    glyphs::{components, generate_with_ai, generate_with_components, MODEL},
    ink_bitmap,
    outline::EmBox,
};
use ink_contract::fixtures::strokes;
use kurbo::Shape;

#[test]
fn slots_come_from_the_same_samples_in_the_same_places() {
    let st = strokes("layouts_6.json");
    let (from_strokes, from_bitmaps) = (
        components(&st, MODEL, EmBox::DEFAULT),
        ink_bitmap::components(&st, &ink_bitmap::draw_role_bitmaps(&st), MODEL, EmBox::DEFAULT),
    );
    assert_eq!(from_strokes.keys().collect::<Vec<_>>(), from_bitmaps.keys().collect::<Vec<_>>());
    for (slot, a) in &from_strokes {
        let (b, a_box) = (&from_bitmaps[slot], a.outline.path.bounding_box());
        assert_eq!(a.sample_id, b.sample_id);
        let b_box = b.outline.path.bounding_box();
        for (x, y) in [(a_box.x0, b_box.x0), (a_box.x1, b_box.x1), (a_box.y0, b_box.y0), (a_box.y1, b_box.y1)] {
            assert!((x - y).abs() < 8.0, "{slot:?}: {a_box:?} vs {b_box:?}");
        }
        // 비트맵을 따서 만든 윤곽도 점 수가 한도(글리프당 65,535)에 한참 못 미친다.
        let points = b.outline.path.elements().len();
        assert!(points < 1500, "{slot:?}: {points}점");
    }
}

#[test]
fn bitmap_components_build_the_same_font() {
    let st = strokes("layouts_6.json");
    let comps = ink_bitmap::components(&st, &ink_bitmap::draw_role_bitmaps(&st), MODEL, EmBox::DEFAULT);
    let a = generate_with_components(&st, comps, &[], "테스트", 0, Rules::NONE).unwrap();
    let b = generate_with_ai(&st, &[], "테스트", 0, Rules::NONE).unwrap();
    assert_eq!(a.report.mapped, b.report.mapped);
    assert_eq!(a.report.components.len(), b.report.components.len());
}

#[test]
fn ai_input_matches_the_written_font_input() {
    let st = strokes("layouts_6.json");
    let from_bitmaps = ink_bitmap::dm_input(&st, &ink_bitmap::draw_role_bitmaps(&st)).unwrap();
    let from_ttf = dm_input::prepare(&written_font(&st, "Written", 0).unwrap()).unwrap();
    assert_eq!(from_bitmaps.refs.iter().map(|(c, _)| *c).collect::<String>(), "가각값고과곽국");
    assert_eq!(from_bitmaps.targets, from_ttf.targets);
    // 같은 글씨의 두 입력은 잉크가 대부분 겹친다.
    for ((ch, a), (_, b)) in from_bitmaps.refs.iter().zip(&from_ttf.refs) {
        let (mut both, mut either) = (0usize, 0usize);
        for (x, y) in a.iter().zip(b) {
            both += usize::from(*x < 128 && *y < 128);
            either += usize::from(*x < 128 || *y < 128);
        }
        assert!(both as f64 / either as f64 > 0.8, "{ch}: IoU {}", both as f64 / either as f64);
    }
}

#[test]
fn wrong_size_bitmaps_fall_back_to_stroke_outlines() {
    let st = strokes("layouts_6.json");
    let mut bad = ink_bitmap::draw_role_bitmaps(&st);
    for b in &mut bad {
        b.pixels.truncate(10);
    }
    // 비트맵 윤곽이 없는 슬롯은 획 윤곽으로 채운다.
    let fallback = ink_bitmap::components(&st, &bad, MODEL, EmBox::DEFAULT);
    assert_eq!(fallback.keys().collect::<Vec<_>>(), components(&st, MODEL, EmBox::DEFAULT).keys().collect::<Vec<_>>());
    assert!(ink_bitmap::dm_input(&st, &bad).is_err());
}
