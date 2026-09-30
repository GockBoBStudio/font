//! AI 조각을 사용자 펜 굵기로 다시 그린다(`ai_font::ai_pieces`).
//!
//! AI가 그린 획은 사용자의 마커보다 굵어, 조각을 그대로 쓰면 쓴 슬롯과 한 글자에서 굵기가 어긋난다. 조각의 중심선(세선화)을
//! 뽑아 사용자 펜 지름의 반을 반지름으로 다시 굵힌다. 굵히기는 중심선까지의 거리 장을 잉크 0.5 등고선으로 자르므로
//! 반 픽셀보다 곱게 굵기가 맞는다. 거리는 이미지→폰트 변환(`Placement`)의 가로·세로 배율로 재어 폰트 단위에서 둥글다.

use crate::ai_font::Placement;

/// 0(흰색)~255(잉크 없음) 회색조로 다시 그린 조각. `ai_font::glyph_outline`이 그대로 받는 형식이다(0 = 잉크).
/// `width`는 사용자 펜 지름(폰트 단위). 잉크가 없으면 전부 흰색이다.
pub fn redraw(piece: &[bool], size: usize, at: Placement, width: f64) -> Vec<u8> {
    assert_eq!(piece.len(), size * size, "이미지 크기");
    let skeleton = thin(piece, size);
    let radius = width / 2.0;
    // 등고선(0.5)이 반지름에 오도록 잉크 = 0.5 + (반지름 − 거리)/한 픽셀 폭. 가로·세로 배율 중 큰 쪽을 한 픽셀로 본다.
    let soft = at.sx.max(at.sy);
    let reach = ((radius + soft) / at.sx.min(at.sy)).ceil() as isize;
    let mut dist = vec![f64::INFINITY; size * size];
    for (i, _) in skeleton.iter().enumerate().filter(|(_, &on)| on) {
        let (x, y) = ((i % size) as isize, (i / size) as isize);
        for dy in -reach..=reach {
            for dx in -reach..=reach {
                let (px, py) = (x + dx, y + dy);
                if px < 0 || py < 0 || px >= size as isize || py >= size as isize {
                    continue;
                }
                let d = ((dx as f64 * at.sx).powi(2) + (dy as f64 * at.sy).powi(2)).sqrt();
                let cell = &mut dist[py as usize * size + px as usize];
                *cell = cell.min(d);
            }
        }
    }
    dist.iter().map(|&d| (255.0 * (1.0 - (0.5 + (radius - d) / soft).clamp(0.0, 1.0))).round() as u8).collect()
}

/// Zhang–Suen 세선화. 8방향 이웃을 위(P2)부터 시계 방향으로 P2..P9로 부른다.
fn thin(mask: &[bool], size: usize) -> Vec<bool> {
    let mut img = mask.to_vec();
    let at = |img: &[bool], x: isize, y: isize| {
        x >= 0 && y >= 0 && (x as usize) < size && (y as usize) < size && img[y as usize * size + x as usize]
    };
    loop {
        let mut changed = false;
        for step in 0..2 {
            let mut remove = Vec::new();
            for y in 0..size as isize {
                for x in 0..size as isize {
                    if !at(&img, x, y) {
                        continue;
                    }
                    let n = [
                        at(&img, x, y - 1),
                        at(&img, x + 1, y - 1),
                        at(&img, x + 1, y),
                        at(&img, x + 1, y + 1),
                        at(&img, x, y + 1),
                        at(&img, x - 1, y + 1),
                        at(&img, x - 1, y),
                        at(&img, x - 1, y - 1),
                    ];
                    let count = n.iter().filter(|&&b| b).count();
                    let transitions = (0..8).filter(|&k| !n[k] && n[(k + 1) % 8]).count();
                    let (a, b) = if step == 0 {
                        (n[0] && n[2] && n[4], n[2] && n[4] && n[6])
                    } else {
                        (n[0] && n[2] && n[6], n[0] && n[4] && n[6])
                    };
                    if (2..=6).contains(&count) && transitions == 1 && !a && !b {
                        remove.push(y as usize * size + x as usize);
                    }
                }
            }
            changed |= !remove.is_empty();
            for i in remove {
                img[i] = false;
            }
        }
        if !changed {
            return img;
        }
    }
}
