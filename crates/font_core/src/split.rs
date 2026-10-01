//! AI가 만든 음절 이미지에서 초·중·종성 조각을 떼어 낸다(조각 방식, ML_PLAN 「조각 방식: 앱 본 경로」).
//!
//! `ml/handwriting/slot_split.py`를 옮긴 것이다. 같은 입력에서 같은 조각과 같은 "깔끔함" 판정을 낸다(`fixtures/split`).
//! 1. 음절의 역할 구역(Noto 안내 글자에서 구한 칸 좌표, `role_table.bin`)을 생성 이미지 좌표로 옮겨 역할별 마스크를 만든다.
//!    이미지의 잉크 상자와 Noto 잉크 상자를 선형으로 대응시킨다. 칸 끝에 닿은 구역은 칸 밖까지 넓힌다(생성 글자가
//!    Noto보다 삐져나올 수 있다).
//! 2. 잉크를 8방향 연결 덩어리로 나누고(잡티는 뺀다) 덩어리마다 가장 많이 겹치는 역할이 주인이다.
//! 3. 역할마다 조각은 그 역할이 가진 덩어리의 합이다. 모든 역할이 덩어리를 가졌고, 그 역할에 `TOUCH` 이상 걸친 덩어리가
//!    모두 `PURE` 이상 들어 있으면 깔끔하다고 본다(다른 자모와 붙어 있으면 깔끔하지 않다).
//!
//! 역할 구역 표는 `scripts/gen_role_table.py`가 만든다. 구역을 못 구한 음절(자모가 겹치는 모양)은 `None`이다.

use ink_contract::VowelLayout;

use crate::{guide::CellBox, jamo::Syllable};

/// 이보다 어두우면 잉크.
pub const INK: u8 = 128;
/// 이보다 작은 덩어리는 잡티.
pub const MIN_PIXELS: usize = 6;
/// 덩어리가 이 비율 이상 걸친 역할에 "닿았다"고 본다.
pub const TOUCH: f64 = 0.15;
/// 닿은 덩어리는 그 역할에 이 비율 이상 들어 있어야 깔끔하다.
pub const PURE: f64 = 0.85;

/// 표의 한 음절 기록: 경계 x·y·b와 Noto 잉크 상자 x0 y0 x1 y1(i16 ×10000, little-endian). 못 구했으면 전부 `i16::MIN`.
static TABLE: &[u8] = include_bytes!("role_table.bin");
const RECORD: usize = 14;
const SCALE: f64 = 10000.0;

/// 음절의 역할 구역(칸 좌표, y 아래)과 안내 글자의 잉크 상자. `roles`는 초·중(·종)성 순이고 역할마다 사각형 1~2개다.
#[derive(Debug, Clone, PartialEq)]
pub struct RoleLayout {
    pub roles: Vec<Vec<CellBox>>,
    pub ink: CellBox,
}

fn rect(x0: f64, y0: f64, x1: f64, y1: f64) -> CellBox {
    CellBox { x0, y0, x1, y1 }
}

/// 11,172자 어느 음절이든 역할 구역을 복원한다. 표에 구역이 없는 음절은 `None`.
pub fn role_layout(ch: char) -> Option<RoleLayout> {
    let s = Syllable::decompose(ch as u32)?;
    let at = (ch as u32 - 0xAC00) as usize * RECORD;
    let rec = TABLE.get(at..at + RECORD)?;
    let v = |k: usize| i16::from_le_bytes([rec[2 * k], rec[2 * k + 1]]);
    if v(0) == i16::MIN {
        return None;
    }
    let f = |k: usize| f64::from(v(k)) / SCALE;
    let (x, y, b) = (f(0), f(1), f(2));
    let mut roles = match s.layout().vowel {
        VowelLayout::Vertical => vec![vec![rect(0.0, 0.0, x, b)], vec![rect(x, 0.0, 1.0, b)]],
        VowelLayout::Horizontal => vec![vec![rect(0.0, 0.0, 1.0, y)], vec![rect(0.0, y, 1.0, b)]],
        VowelLayout::Mixed => {
            vec![vec![rect(0.0, 0.0, x, y)], vec![rect(x, 0.0, 1.0, b), rect(0.0, y, x, b)]]
        }
    };
    if s.has_final() {
        roles.push(vec![rect(0.0, b, 1.0, 1.0)]);
    }
    Some(RoleLayout { roles, ink: rect(f(3), f(4), f(5), f(6)) })
}

/// 역할마다 (깔끔한가, 떼어 낸 잉크). 조각은 이미지와 같은 크기의 행 우선 마스크(`true`가 잉크)다.
#[derive(Debug, Clone, PartialEq)]
pub struct Split {
    pub size: usize,
    pub clean: Vec<bool>,
    pub pieces: Vec<Vec<bool>>,
}

/// 생성 이미지(한 변 `size`의 행 우선 회색조, 0 검정)에서 음절의 조각을 뗀다. 잉크가 없거나 구역을 모르는 음절은 `None`.
pub fn split(pixels: &[u8], size: usize, syllable: char) -> Option<Split> {
    assert_eq!(pixels.len(), size * size, "이미지 크기");
    let layout = role_layout(syllable)?;
    let ink: Vec<bool> = pixels.iter().map(|&p| p < INK).collect();
    let masks = role_masks(&layout, &ink, size)?;
    let comps = components(&ink, size);
    let fractions: Vec<Vec<f64>> = comps
        .iter()
        .map(|c| masks.iter().map(|m| c.iter().filter(|&&i| m[i]).count() as f64 / c.len() as f64).collect())
        .collect();
    // 겹침이 같으면 앞 역할이 주인이다(numpy `argmax`와 같다).
    let owner: Vec<usize> = fractions
        .iter()
        .map(|f| f.iter().enumerate().fold(0, |best, (r, &v)| if v > f[best] { r } else { best }))
        .collect();
    let every_role = (0..masks.len()).all(|r| owner.contains(&r));
    let mut clean = Vec::with_capacity(masks.len());
    let mut pieces = Vec::with_capacity(masks.len());
    for r in 0..masks.len() {
        let mut touching = fractions.iter().map(|f| f[r]).filter(|&v| v >= TOUCH).peekable();
        clean.push(every_role && touching.peek().is_some() && touching.all(|v| v >= PURE));
        let mut piece = vec![false; size * size];
        for (c, _) in comps.iter().zip(&owner).filter(|(_, &o)| o == r) {
            c.iter().for_each(|&i| piece[i] = true);
        }
        pieces.push(piece);
    }
    Some(Split { size, clean, pieces })
}

/// 분할 모델(`ml/ondevice/export_seg_litert.py`, 입력 [1,4,size,size])의 입력: 채널 순서 잉크, 초성·중성·종성 구역(받침이
/// 없으면 종성 구역은 0)을 채널 우선 행 우선 f32로 편다(`ml/handwriting/pq_seg_train.py`와 같다). 잉크가 없거나 구역을
/// 모르는 음절은 `None`.
pub fn seg_input(pixels: &[u8], size: usize, syllable: char) -> Option<Vec<f32>> {
    assert_eq!(pixels.len(), size * size, "이미지 크기");
    let layout = role_layout(syllable)?;
    let ink: Vec<bool> = pixels.iter().map(|&p| p < INK).collect();
    let masks = role_masks(&layout, &ink, size)?;
    let mut out = Vec::with_capacity(4 * size * size);
    out.extend(ink.iter().map(|&b| f32::from(u8::from(b))));
    for r in 0..3 {
        match masks.get(r) {
            Some(m) => out.extend(m.iter().map(|&b| f32::from(u8::from(b)))),
            None => out.resize(out.len() + size * size, 0.0),
        }
    }
    Some(out)
}

/// 분할 모델 출력의 역할 마스크(역할 3개를 이어 붙이고 역할마다 `size²`비트를 numpy `packbits(bitorder="little")`로 묶음, 로짓 > 0)에서
/// 역할 조각을 만든다: 마스크이고 잉크인 픽셀(`ml/handwriting/pq_seg_eval.py`의 `run`과 같다). 잉크 기준은 `seg_input`과 같은 `INK`다.
pub fn pieces_from_bits(pixels: &[u8], size: usize, bits: &[u8]) -> Option<Vec<Vec<bool>>> {
    let n = size * size;
    let per = n.div_ceil(8);
    if pixels.len() != n || bits.len() != 3 * per {
        return None;
    }
    Some(
        (0..3)
            .map(|r| (0..n).map(|i| pixels[i] < INK && bits[r * per + i / 8] >> (i % 8) & 1 == 1).collect())
            .collect(),
    )
}

/// 칸 좌표 구역을 이미지 좌표로 옮긴 역할별 마스크. 잉크가 없으면 `None`.
fn role_masks(layout: &RoleLayout, ink: &[bool], size: usize) -> Option<Vec<Vec<bool>>> {
    let (mut x0, mut x1, mut y0, mut y1) = (usize::MAX, 0, usize::MAX, 0);
    for (i, _) in ink.iter().enumerate().filter(|(_, &on)| on) {
        let (x, y) = (i % size, i / size);
        (x0, x1, y0, y1) = (x0.min(x), x1.max(x + 1), y0.min(y), y1.max(y + 1));
    }
    if x1 == 0 {
        return None;
    }
    let (gx0, gy0) = (x0 as f64, y0 as f64);
    let (gw, gh) = (((x1 - x0).max(1)) as f64, ((y1 - y0).max(1)) as f64);
    let n = layout.ink;
    // 생성 이미지 픽셀 중심 → Noto 칸 좌표
    let cx: Vec<f64> = (0..size).map(|x| n.x0 + ((x as f64 + 0.5) - gx0) / gw * (n.x1 - n.x0)).collect();
    let cy: Vec<f64> = (0..size).map(|y| n.y0 + ((y as f64 + 0.5) - gy0) / gh * (n.y1 - n.y0)).collect();
    Some(
        layout
            .roles
            .iter()
            .map(|rects| {
                // 칸 끝 구역은 칸 밖까지 넓힌다.
                let wide: Vec<[f64; 4]> = rects
                    .iter()
                    .map(|r| {
                        [
                            if r.x0 <= 0.0 { -9.0 } else { r.x0 },
                            if r.y0 <= 0.0 { -9.0 } else { r.y0 },
                            if r.x1 >= 1.0 { 9.0 } else { r.x1 },
                            if r.y1 >= 1.0 { 9.0 } else { r.y1 },
                        ]
                    })
                    .collect();
                (0..size * size)
                    .map(|i| {
                        let (x, y) = (cx[i % size], cy[i / size]);
                        wide.iter().any(|w| x >= w[0] && x < w[2] && y >= w[1] && y < w[3])
                    })
                    .collect()
            })
            .collect(),
    )
}

/// 8방향으로 이어진 잉크 덩어리(픽셀 위치 목록). `MIN_PIXELS`보다 작은 것은 뺀다.
fn components(ink: &[bool], size: usize) -> Vec<Vec<usize>> {
    let mut seen = vec![false; ink.len()];
    let mut out = Vec::new();
    for start in 0..ink.len() {
        if !ink[start] || seen[start] {
            continue;
        }
        let mut comp = Vec::new();
        let mut stack = vec![start];
        seen[start] = true;
        while let Some(i) = stack.pop() {
            comp.push(i);
            let (x, y) = ((i % size) as isize, (i / size) as isize);
            for (dx, dy) in [(-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)] {
                let (nx, ny) = (x + dx, y + dy);
                if nx < 0 || ny < 0 || nx >= size as isize || ny >= size as isize {
                    continue;
                }
                let j = ny as usize * size + nx as usize;
                if ink[j] && !seen[j] {
                    seen[j] = true;
                    stack.push(j);
                }
            }
        }
        if comp.len() >= MIN_PIXELS {
            out.push(comp);
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn table_covers_every_syllable_but_a_few() {
        assert_eq!(TABLE.len(), 11172 * RECORD);
        let missing = Syllable::all().filter(|s| role_layout(s.to_char()).is_none()).count();
        assert!(missing < 100, "{missing}");
    }

    #[test]
    fn layouts_tile_the_cell() {
        for s in Syllable::all() {
            let Some(l) = role_layout(s.to_char()) else { continue };
            assert_eq!(l.roles.len(), if s.has_final() { 3 } else { 2 }, "{}", s.to_char());
            let area: f64 = l.roles.iter().flatten().map(|b| (b.x1 - b.x0) * (b.y1 - b.y0)).sum();
            assert!((area - 1.0).abs() < 1e-9, "{} {area}", s.to_char());
        }
    }

    #[test]
    fn matches_guide_regions_for_guide_syllables() {
        for s in crate::coverage::guide_syllables() {
            let (Some(a), Some(b)) = (role_layout(s.to_char()), crate::guide::role_regions(s.to_char())) else {
                panic!("{}", s.to_char());
            };
            for (mine, theirs) in a.roles.iter().zip([b.l, b.v, b.t]) {
                assert_eq!(mine.len(), theirs.len(), "{}", s.to_char());
                for (m, t) in mine.iter().zip(theirs) {
                    // 표는 1/10000, 안내 표는 1/1000 자리까지라 둘 다 같은 반올림 안에 든다.
                    let d =
                        (m.x0 - t.x0).abs().max((m.y0 - t.y0).abs()).max((m.x1 - t.x1).abs()).max((m.y1 - t.y1).abs());
                    assert!(d < 1e-3, "{} {m:?} {t:?}", s.to_char());
                }
            }
        }
    }

    /// 칸에서 직사각형(칸 좌표)을 칠한 이미지(검정 = 잉크).
    fn draw(size: usize, rects: &[(f64, f64, f64, f64)]) -> Vec<u8> {
        let mut px = vec![255u8; size * size];
        for &(x0, y0, x1, y1) in rects {
            for y in (y0 * size as f64) as usize..(y1 * size as f64) as usize {
                for x in (x0 * size as f64) as usize..(x1 * size as f64) as usize {
                    px[y * size + x] = 0;
                }
            }
        }
        px
    }

    #[test]
    fn separated_pieces_are_clean_and_land_in_their_roles() {
        // 가: 초성은 왼쪽, 중성은 오른쪽.
        let img = draw(64, &[(0.05, 0.2, 0.4, 0.8), (0.65, 0.05, 0.75, 0.95)]);
        let s = split(&img, 64, '가').unwrap();
        assert_eq!(s.clean, [true, true]);
        assert_eq!(s.pieces[0].iter().filter(|&&b| b).count() + s.pieces[1].iter().filter(|&&b| b).count(), {
            img.iter().filter(|&&p| p < INK).count()
        });
        assert!(s.pieces[0][20 * 64 + 10] && !s.pieces[0][20 * 64 + 44] && s.pieces[1][20 * 64 + 44]);
    }

    #[test]
    fn touching_pieces_are_not_clean() {
        // 두 자모가 이어진 한 덩어리는 어느 역할에도 깔끔하게 속하지 않는다.
        let img = draw(64, &[(0.05, 0.4, 0.75, 0.55), (0.65, 0.05, 0.75, 0.95)]);
        let s = split(&img, 64, '가').unwrap();
        assert_eq!(s.clean, [false, false]);
    }

    #[test]
    fn a_missing_role_makes_nothing_clean() {
        let img = draw(64, &[(0.05, 0.2, 0.4, 0.8)]);
        assert_eq!(split(&img, 64, '가').unwrap().clean, [false, false]);
    }

    #[test]
    fn specks_are_ignored_and_blank_images_have_no_split() {
        let mut img = draw(64, &[(0.05, 0.2, 0.4, 0.8), (0.65, 0.05, 0.75, 0.95)]);
        img[3 * 64 + 3] = 0; // 한 픽셀 잡티
        let s = split(&img, 64, '가').unwrap();
        assert_eq!(s.clean, [true, true]);
        assert!(!s.pieces.iter().any(|p| p[3 * 64 + 3]));
        assert_eq!(split(&vec![255; 64 * 64], 64, '가'), None);
    }

    #[test]
    fn seg_input_stacks_ink_and_three_role_planes() {
        let img = draw(64, &[(0.05, 0.2, 0.4, 0.8), (0.65, 0.05, 0.75, 0.95)]);
        let n = 64 * 64;
        let x = seg_input(&img, 64, '가').unwrap(); // 받침 없음
        assert_eq!(x.len(), 4 * n);
        assert!(img.iter().zip(&x[..n]).all(|(&p, &v)| (p < INK) == (v == 1.0)));
        assert!(x.iter().all(|&v| v == 0.0 || v == 1.0));
        let ones = |x: &[f32], c: usize| x[c * n..(c + 1) * n].iter().filter(|&&v| v == 1.0).count();
        assert!(ones(&x, 1) > 0 && ones(&x, 2) > 0, "초성·중성 구역");
        assert_eq!(ones(&x, 3), 0, "받침이 없으면 종성 구역은 0");
        assert_eq!(ones(&x, 1) + ones(&x, 2), n, "초성·중성 구역이 칸을 나눠 덮는다");
        let t = seg_input(&img, 64, '각').unwrap();
        assert!(ones(&t, 3) > 0, "받침이 있으면 종성 구역이 채워진다");
        assert_eq!(seg_input(&vec![255; n], 64, '가'), None);
    }
}
