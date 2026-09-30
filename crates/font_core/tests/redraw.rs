//! `redraw::redraw`: 조각을 중심선 기준으로 목표 펜 굵기로 다시 그린다.

use font_core::{ai_font::Placement, redraw::redraw};

const SIZE: usize = 128;

/// 가로 획(두께 `thick`픽셀, 길이 80)과 세로 획을 십자로 놓은 조각.
fn cross(thick: usize) -> Vec<bool> {
    let mut m = vec![false; SIZE * SIZE];
    for y in 0..SIZE {
        for x in 0..SIZE {
            let bar_h = (24..104).contains(&x) && (64 - thick / 2..64 + thick.div_ceil(2)).contains(&y);
            let bar_v = (24..104).contains(&y) && (64 - thick / 2..64 + thick.div_ceil(2)).contains(&x);
            m[y * SIZE + x] = bar_h || bar_v;
        }
    }
    m
}

/// 세로 한 줄(x = `x`)에서 잉크(< 128)인 픽셀 수.
fn column_ink(gray: &[u8], x: usize) -> usize {
    (0..SIZE).filter(|&y| gray[y * SIZE + x] < 128).count()
}

#[test]
fn thick_and_thin_pieces_come_out_at_the_target_width() {
    let at = Placement { x0: 0.0, y0: 900.0, sx: 8.0, sy: 8.0 };
    let width = 64.0; // 8픽셀
    for thick in [14, 5] {
        let gray = redraw(&cross(thick), SIZE, at, width);
        // 십자 팔 한가운데의 가로 획(x = 40)은 세로로 잰 굵기가 곧 획 굵기다.
        let px = column_ink(&gray, 40);
        assert!((7..=9).contains(&px), "원래 {thick}px → {px}px");
    }
}

#[test]
fn anisotropic_placement_keeps_the_width_in_font_units() {
    let at = Placement { x0: 0.0, y0: 900.0, sx: 6.0, sy: 12.0 };
    let gray = redraw(&cross(10), SIZE, at, 72.0);
    let vertical = column_ink(&gray, 40) as f64 * at.sy; // 가로 획을 세로로 잰 굵기
    assert!((vertical - 72.0).abs() <= at.sy, "가로 획 {vertical}");
    let row_ink = (0..SIZE).filter(|&x| gray[80 * SIZE + x] < 128).count() as f64 * at.sx; // 세로 획을 가로로 잰 굵기
    assert!((row_ink - 72.0).abs() <= at.sx, "세로 획 {row_ink}");
}

#[test]
fn empty_piece_stays_blank() {
    let at = Placement { x0: 0.0, y0: 900.0, sx: 8.0, sy: 8.0 };
    assert!(redraw(&vec![false; SIZE * SIZE], SIZE, at, 64.0).iter().all(|&p| p == 255));
}
