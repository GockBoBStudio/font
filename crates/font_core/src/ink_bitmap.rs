//! 화면에서 그린 비트맵(Ink·PencilKit)으로 AI 입력과 쓴 슬롯 윤곽을 만든다.
//!
//! 앱이 음절 칸과 그 둘레를 `dm_input::FRAME_SIZE`² 회색조로 그려 넘긴다(표본·역할마다 한 장). 필압으로 달라진 굵기가 그대로 들어가고,
//! AI는 입력 굵기를 따라 그리므로(ML_PLAN 「입력 굵기와 출력 굵기」) 쓴 슬롯과 AI 조각의 굵기가 따로 맞출 것 없이 같다.
//! 획에서 고정 굵기 윤곽을 만드는 경로(`glyphs::components`)는 비트맵이 없는 프로젝트(규칙 기반 236자, iOS)용으로 남아 있다.

use std::collections::{BTreeMap, HashMap};

use ink_contract::{Role, Stroke};

use crate::{
    ai_font::{traced_outline, Placement},
    coverage::{FinalModel, Slot},
    dm_input::{prepare_from_bitmaps, CellBitmap, DmInput, DmInputError, CELL_SIZE, FRAME_SIZE, MARGIN},
    glyphs::{components_with, Component},
    outline::{stroke_outline, EmBox, Outline},
};

/// 한 표본의 한 역할 획만 그린 프레임 비트맵.
#[derive(Debug, Clone)]
pub struct RoleBitmap {
    pub sample_id: String,
    pub role: Role,
    /// `FRAME_SIZE`² 행 우선, 0 검정 잉크.
    pub pixels: Vec<u8>,
}

/// 비트맵 따기 허용 오차(픽셀)·잡티 면적(픽셀²). AI 이미지(128², `ai_font`)와 폰트 단위로 같은 값이 되게 해상도에 맞췄다.
const TRACE_TOLERANCE: f64 = 0.7;
const MIN_AREA: f64 = 12.0;

/// 프레임 비트맵 → 폰트 단위 윤곽. 잡티뿐이면 `None`.
pub fn frame_outline(pixels: &[u8], em: EmBox) -> Option<Outline> {
    if pixels.len() != FRAME_SIZE * FRAME_SIZE {
        return None;
    }
    let k = f64::from(em.units_per_em) / CELL_SIZE as f64;
    let margin = MARGIN as f64 * k;
    let at = Placement { x0: -margin, y0: f64::from(em.ascender) + margin, sx: k, sy: k };
    traced_outline(pixels, FRAME_SIZE, at, TRACE_TOLERANCE, MIN_AREA)
}

/// 쓴 슬롯의 컴포넌트: 슬롯을 채운 (표본, 역할)의 비트맵에서 윤곽을 딴다. 어느 표본을 쓰는지는 `glyphs::components`와 같다.
/// 비트맵이 없거나 잡티뿐인 슬롯은 획의 고정 굵기 윤곽(`outline::stroke_outline`)으로 채운다. 비트맵이 하나도 없으면 `glyphs::components`와 같다.
pub fn components(
    strokes: &[Stroke],
    bitmaps: &[RoleBitmap],
    model: FinalModel,
    em: EmBox,
) -> BTreeMap<Slot, Component> {
    let by_key: HashMap<(&str, Role), &RoleBitmap> =
        bitmaps.iter().map(|b| ((b.sample_id.as_str(), b.role), b)).collect();
    components_with(strokes, model, |sample, role, ss| {
        by_key.get(&(sample, role)).and_then(|b| frame_outline(&b.pixels, em)).unwrap_or_else(|| {
            let mut outline = Outline::default();
            for s in ss {
                outline.extend(stroke_outline(s, em));
            }
            outline
        })
    })
}

/// AI 입력: 음절마다 가장 나중에 쓴 표본의 역할 비트맵을 겹쳐(잉크가 있는 쪽을 남김) 한 장으로 만든다(`dm_input::prepare_from_bitmaps`).
/// 비트맵이 없는 표본은 건너뛴다.
pub fn dm_input(strokes: &[Stroke], bitmaps: &[RoleBitmap]) -> Result<DmInput, DmInputError> {
    let mut sample_of: BTreeMap<u32, &str> = BTreeMap::new();
    for s in strokes {
        sample_of.insert(s.syllable, s.sample_id.as_str());
    }
    let used: std::collections::HashSet<&str> = sample_of.values().copied().collect();
    let mut merged: BTreeMap<&str, Vec<u8>> = BTreeMap::new();
    for b in bitmaps.iter().filter(|b| b.pixels.len() == FRAME_SIZE * FRAME_SIZE && used.contains(b.sample_id.as_str()))
    {
        match merged.entry(b.sample_id.as_str()) {
            std::collections::btree_map::Entry::Vacant(e) => {
                e.insert(b.pixels.clone());
            }
            std::collections::btree_map::Entry::Occupied(mut e) => {
                for (a, &p) in e.get_mut().iter_mut().zip(&b.pixels) {
                    *a = (*a).min(p);
                }
            }
        }
    }
    let cells: Vec<CellBitmap> = sample_of
        .into_iter()
        .filter_map(|(cp, sample)| Some(CellBitmap { ch: char::from_u32(cp)?, pixels: merged.remove(sample)? }))
        .collect();
    prepare_from_bitmaps(&cells)
}

/// 화면 렌더러가 없는 곳(시험·Mac 도구)에서 쓰는 대용: 획 중심선을 따라 `nominal_width` 지름의 원을 찍어 프레임 비트맵 한 장을 그린다.
pub fn draw_strokes(strokes: &[&Stroke]) -> Vec<u8> {
    let mut pixels = vec![255u8; FRAME_SIZE * FRAME_SIZE];
    let cell = CELL_SIZE as f64;
    let last = FRAME_SIZE - 1;
    for s in strokes {
        let r = s.tool.nominal_width * cell / 2.0;
        let pts: Vec<(f64, f64)> = s.cell_points().collect();
        let mut stamps = pts.clone();
        for w in pts.windows(2) {
            // 인접 점 사이를 반 픽셀 간격으로 메운다.
            let n = ((w[1].0 - w[0].0).hypot(w[1].1 - w[0].1) * cell * 2.0).ceil().max(1.0) as usize;
            stamps.extend((1..n).map(|i| {
                let t = i as f64 / n as f64;
                (w[0].0 + (w[1].0 - w[0].0) * t, w[0].1 + (w[1].1 - w[0].1) * t)
            }));
        }
        for (cx, cy) in stamps {
            let (px, py) = (cx * cell + MARGIN as f64, cy * cell + MARGIN as f64);
            for y in (py - r).floor().max(0.0) as usize..=((py + r).ceil().max(0.0) as usize).min(last) {
                for x in (px - r).floor().max(0.0) as usize..=((px + r).ceil().max(0.0) as usize).min(last) {
                    if (x as f64 + 0.5 - px).hypot(y as f64 + 0.5 - py) <= r {
                        pixels[y * FRAME_SIZE + x] = 0;
                    }
                }
            }
        }
    }
    pixels
}

/// `draw_strokes`로 표본·역할마다 한 장씩 그린다(활성 획 순서대로).
pub fn draw_role_bitmaps(strokes: &[Stroke]) -> Vec<RoleBitmap> {
    let mut keys: Vec<(&str, Role)> = Vec::new();
    for s in strokes {
        if !keys.contains(&(s.sample_id.as_str(), s.role)) {
            keys.push((s.sample_id.as_str(), s.role));
        }
    }
    keys.into_iter()
        .map(|(sample_id, role)| {
            let group: Vec<&Stroke> = strokes.iter().filter(|s| s.sample_id == sample_id && s.role == role).collect();
            RoleBitmap { sample_id: sample_id.to_owned(), role, pixels: draw_strokes(&group) }
        })
        .collect()
}
