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

/// TTF 그림 상자를 프레임 비트맵에 그대로 붙인다(줄 위가 칸 맨 위). 칸 틀의 기준선은 TTF의 정수 줄 높이(226)가 아니라 225.28이다.
fn cells_from_ttf(ttf: &[u8]) -> Vec<dm_input::CellBitmap> {
    const F: usize = dm_input::FRAME_SIZE;
    const M: usize = dm_input::MARGIN;
    dm_input::debug_stages(ttf)
        .unwrap()
        .into_iter()
        .map(|s| {
            let mut pixels = vec![255u8; F * F];
            let top = M + s.offset.1 as usize;
            for r in 0..s.roi.1 {
                pixels[(top + r) * F + M..][..s.roi.0].copy_from_slice(&s.pixels[r * s.roi.0..][..s.roi.0]);
            }
            dm_input::CellBitmap { ch: s.ch, pixels }
        })
        .collect()
}

#[test]
fn bitmap_input_matches_ttf_input() {
    let ttf = fixture_ttf();
    let (from_ttf, from_cells) =
        (dm_input::prepare(&ttf).unwrap(), dm_input::prepare_from_bitmaps(&cells_from_ttf(&ttf)).unwrap());
    // FreeType 그림 상자는 제어점 상자라 잉크보다 1행 넓을 수 있다('값'). 그 글자는 한 행 어긋난 만큼 모양이 달라도 잉크는 거의 겹친다.
    assert_eq!(from_ttf.refs.len(), from_cells.refs.len());
    for ((ch, a), (_, b)) in from_ttf.refs.iter().zip(&from_cells.refs) {
        let (mut both, mut either) = (0, 0);
        for (x, y) in a.iter().zip(b) {
            both += usize::from(*x < 128 && *y < 128);
            either += usize::from(*x < 128 || *y < 128);
        }
        assert!(both as f64 / either as f64 > 0.9, "{ch}: IoU {}", both as f64 / either as f64);
    }
    assert_eq!(from_ttf.targets, from_cells.targets);
    let (a, b) = (from_ttf.placement, from_cells.placement);
    for (x, y) in [(a.x0, b.x0), (a.sx, b.sx), (a.sy, b.sy)] {
        assert!((x - y).abs() / x.abs() < 0.01, "{x} vs {y}");
    }
    // 칸 틀의 기준선이 0.72픽셀(= 0.72·1000/256 font unit) 위라 y0가 그만큼 다르다.
    assert!((a.y0 - b.y0 - 0.72 * 1000.0 / 256.0).abs() < 6.0, "{} vs {}", a.y0, b.y0);
}

/// 프레임 비트맵에 칸 좌표 (x0..x1, y0..y1) 사각형 하나를 칠한다.
fn rect_frame(x: (f64, f64), y: (f64, f64)) -> Vec<u8> {
    const F: usize = dm_input::FRAME_SIZE;
    let (cell, m) = (dm_input::CELL_SIZE as f64, dm_input::MARGIN as f64);
    let px = |v: f64| (v * cell + m) as usize;
    let mut pixels = vec![255u8; F * F];
    for r in px(y.0)..px(y.1) {
        for c in px(x.0)..px(x.1) {
            pixels[r * F + c] = 0;
        }
    }
    pixels
}

fn font_bounds(frame: Vec<u8>) -> kurbo::Rect {
    let input = dm_input::prepare_from_bitmaps(&[dm_input::CellBitmap { ch: '가', pixels: frame }]).unwrap();
    assert_eq!(input.refs.len(), 1);
    let outline = font_core::ai_font::glyph_outline(&input.refs[0].1, dm_input::IMAGE_SIZE, input.placement).unwrap();
    kurbo::Shape::bounding_box(&outline.path)
}

#[test]
fn bitmap_input_keeps_cell_coordinates() {
    // 칸의 x 0.2~0.8, y 0.3~0.7 사각형 하나. 참고 이미지를 변환대로 되돌리면 폰트 좌표의 같은 사각형이어야 한다.
    let b = font_bounds(rect_frame((0.2, 0.8), (0.3, 0.7)));
    // 폰트 좌표(y 위): x 200~800, y 880 − 0.7·1000 = 180 ~ 580
    for (got, want) in [(b.x0, 200.0), (b.x1, 800.0), (b.y0, 180.0), (b.y1, 580.0)] {
        assert!((got - want).abs() < 8.0, "{got} vs {want}");
    }
}

#[test]
fn bitmap_input_keeps_ink_outside_the_cell() {
    // 칸 아래(y 1.0)와 왼쪽(x 0)을 넘어간 획도 잘리지 않고 같은 좌표로 돌아온다.
    let b = font_bounds(rect_frame((-0.1, 0.5), (0.4, 1.15)));
    for (got, want) in [(b.x0, -100.0), (b.x1, 500.0), (b.y0, 880.0 - 1150.0), (b.y1, 880.0 - 400.0)] {
        assert!((got - want).abs() < 8.0, "{got} vs {want}");
    }
}

#[test]
fn bitmap_input_skips_blank_and_non_hangul() {
    const F: usize = dm_input::FRAME_SIZE;
    let blank = dm_input::CellBitmap { ch: '가', pixels: vec![255; F * F] };
    let latin = dm_input::CellBitmap { ch: 'a', pixels: vec![0; F * F] };
    let short = dm_input::CellBitmap { ch: '나', pixels: vec![0; 10] };
    assert!(dm_input::prepare_from_bitmaps(&[blank, latin, short]).is_err());
}
