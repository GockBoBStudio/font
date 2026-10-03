//! 기기 안 AI 생성 입력(ML_PLAN 「기기 안 생성」): 쓴 글자 TTF(`ai_font::written_font`) → 공개 DM-Font 참고 이미지와
//! 이미지 → 폰트 좌표 변환, 만들 글자 목록.
//!
//! 서버(`ml/server/dmfont_server.py`)가 Pillow 9.5 + FreeType로 하던 일을 옮긴 것이다(`dm.render`, `geometry`,
//! `ml/vendor/dmfont/scripts/prepare_dataset.py`의 `render_center_no_offset`).
//! 1. 256px/em으로 글자를 그린다. 그림 상자는 Pillow `getsize − getoffset`과 같다: 가로는 0 ~ 전진폭과 제어점 상자의
//!    합집합(왼쪽으로 나간 만큼 오른쪽에 한 번 더), 세로는 기준선과 제어점 상자의 합집합(픽셀 격자로 내림·올림).
//! 2. 잉크 상자를 잘라, 폰트 전체 최대 그림 상자(`fontmaxsize`) 정사각형에 그림 상자 기준 여백으로 붙인다(그래서 가로·세로가
//!    글자마다 다르게 늘어난다). 128×128로 줄인다(Pillow bilinear, 8비트 고정소수점까지 같게).
//! 3. 참고 글자마다 이미지 → 폰트 좌표 변환을 구해 평균한다(`Placement`).
//!
//! FreeType는 명령어 없는 TrueType를 자동 힌팅(autofit)하지만 여기서는 힌팅하지 않는다. 그래서 윤곽 가장자리 회색 값과
//! 드물게 상자 끝 1px이 서버와 다르다(ML_PLAN에 비교 결과).

use kurbo::{BezPath, PathEl, Point};
use write_fonts::read::{tables::glyf::Glyph, FontRef, TableProvider};

use crate::{ai_font::Placement, jamo::Syllable};

/// 생성 이미지 한 변. 공개 코드 `FontProcessor(sample_size=128)`.
pub const IMAGE_SIZE: usize = 128;
/// 그리는 크기(픽셀/em). 공개 코드 `font_size = sample_size × 2`.
const PPEM: f64 = 256.0;
/// 곡선 평탄화 허용 오차(픽셀).
const FLATTEN_TOLERANCE: f64 = 0.01;

#[derive(Debug, thiserror::Error)]
pub enum DmInputError {
    #[error("폰트를 읽지 못함: {0}")]
    Font(String),
    #[error("그릴 한글 음절이 없음")]
    NoSyllables,
}

/// 기기 안 AI 생성 입력. `to_bytes`가 `ml/ondevice/make_input.py`의 `dm_input.bin`과 같은 형식을 만든다.
pub struct DmInput {
    /// 참고 글자와 128×128 회색조(0 검정, 행 우선). 코드 포인트 순.
    pub refs: Vec<(char, Vec<u8>)>,
    pub placement: Placement,
    /// 만들 음절: 참고가 못 덮는 슬롯을 덮는 최소 계획(`coverage::generation_plan`, 참고 글자는 빠진다).
    pub targets: Vec<char>,
}

impl DmInput {
    /// little-endian: 참고 수 u32, 참고마다 코드 포인트 u32 + 128×128 u8, 변환 f32×4(`x0 y0 sx sy`),
    /// 만들 글자 수 u32, 코드 포인트 u32들.
    pub fn to_bytes(&self) -> Vec<u8> {
        let mut out =
            Vec::with_capacity(8 + self.refs.len() * (4 + IMAGE_SIZE * IMAGE_SIZE) + 16 + 4 * self.targets.len());
        out.extend((self.refs.len() as u32).to_le_bytes());
        for (ch, pixels) in &self.refs {
            out.extend((*ch as u32).to_le_bytes());
            out.extend(pixels);
        }
        let p = self.placement;
        for v in [p.x0, p.y0, p.sx, p.sy] {
            out.extend((v as f32).to_le_bytes());
        }
        out.extend((self.targets.len() as u32).to_le_bytes());
        for ch in &self.targets {
            out.extend((*ch as u32).to_le_bytes());
        }
        out
    }
}

/// 한 글자를 그린 결과. 좌표는 모두 256px/em 픽셀.
struct Drawn {
    ch: char,
    /// 그림 상자 너비·높이(Pillow `getsize − getoffset`).
    roi: (usize, usize),
    /// 그림 상자 왼쪽 위의 글자 원점 기준 위치(Pillow `getoffset`, y 아래 방향은 줄 위 기준).
    offset: (i64, i64),
    /// 그림 상자 안의 회색조(255 흰색).
    pixels: Vec<u8>,
}

/// TTF의 한글 음절을 모두 참고로 삼아 입력을 만든다(서버 `generate`와 같다).
pub fn prepare(ttf: &[u8]) -> Result<DmInput, DmInputError> {
    let ((upm, ascender), drawn) = draw_all(ttf)?;
    Ok(build_input(upm, PPEM, ascender as f64, &drawn))
}

/// 화면에 그린 글자 한 장. 음절 칸 [0,1]²과 그 둘레 `MARGIN`픽셀을 `FRAME_SIZE`² 회색조(0 검정 잉크, 255 흰 바탕, 행 우선)로
/// 그린 것이다. 획이 칸 밖으로 나가도 잘리지 않게 여백을 둔다. 칸 좌표는 폰트 좌표와 `EmBox::DEFAULT`로 이어진다
/// (x = x·upm, y = ascender − y·upm).
pub struct CellBitmap {
    pub ch: char,
    pub pixels: Vec<u8>,
}

/// 칸 한 변(픽셀). 한 픽셀이 폰트 1em/256이라 TTF 경로의 그리는 크기(`PPEM`)와 같다.
pub const CELL_SIZE: usize = PPEM as usize;
/// 칸 둘레 여백(픽셀).
pub const MARGIN: usize = CELL_SIZE / 4;
/// `CellBitmap` 한 변.
pub const FRAME_SIZE: usize = CELL_SIZE + 2 * MARGIN;

/// 화면에서 그린 글자 비트맵을 참고로 삼아 입력을 만든다. `prepare`와 같은 정규화·변환 식을 쓴다.
/// 잉크가 없거나 한글 음절이 아닌 글자, 크기가 맞지 않는 비트맵은 건너뛴다.
pub fn prepare_from_bitmaps(bitmaps: &[CellBitmap]) -> Result<DmInput, DmInputError> {
    let em = crate::outline::EmBox::DEFAULT;
    let upm = f64::from(em.units_per_em);
    // 칸의 위쪽 가장자리가 줄 위(폰트 y = ascender)이므로 줄 위에서 기준선까지가 `ascender / upm·CELL_SIZE` 픽셀이다.
    let ascender = f64::from(em.ascender) / upm * CELL_SIZE as f64;
    let mut drawn: Vec<Drawn> = bitmaps
        .iter()
        .filter(|b| b.pixels.len() == FRAME_SIZE * FRAME_SIZE && Syllable::decompose(b.ch as u32).is_some())
        .filter_map(|b| drawn_from_frame(b.ch, &b.pixels, ascender))
        .collect();
    if drawn.is_empty() {
        return Err(DmInputError::NoSyllables);
    }
    drawn.sort_by_key(|d| d.ch);
    Ok(build_input(upm, PPEM, ascender, &drawn))
}

/// 프레임 비트맵 → 그림 상자. TTF 경로의 상자(`draw`)와 같은 뜻이다: 가로는 0 ~ 전진폭(칸 폭)과 잉크의 합집합(왼쪽으로 나간
/// 만큼 오른쪽에 한 번 더), 세로는 잉크와 기준선의 합집합. 칸 좌표(칸 왼쪽 위가 원점, y 아래)로 잰다.
fn drawn_from_frame(ch: char, frame: &[u8], ascender: f64) -> Option<Drawn> {
    if frame.iter().all(|&p| p == 255) {
        return None;
    }
    let (ink_x, ink_y, ink_w, ink_h) = ink_box(frame, FRAME_SIZE);
    let m = MARGIN as i64;
    let (x0, x1) = (ink_x as i64 - m, (ink_x + ink_w) as i64 - m);
    let (y0, y1) = (ink_y as i64 - m, (ink_y + ink_h) as i64 - m);
    let baseline = ascender.ceil() as i64;
    let (x_min, x_max) = (x0.min(0), x1.max(CELL_SIZE as i64));
    let (top, bottom) = (y0.min(baseline), y1.max(baseline));
    let roi = ((x_max - 2 * x_min) as usize, (bottom - top) as usize);
    let mut pixels = vec![255u8; roi.0 * roi.1];
    for r in 0..roi.1 {
        for c in 0..(x_max - x_min) as usize {
            let (fx, fy) = ((x_min + c as i64 + m) as usize, (top + r as i64 + m) as usize);
            pixels[r * roi.0 + c] = frame[fy * FRAME_SIZE + fx];
        }
    }
    Some(Drawn { ch, roi, offset: (x_min, top), pixels })
}

/// 그림들(코드 포인트 순)에서 참고 이미지·변환·만들 글자를 만든다. `ppem`은 그림의 픽셀/em, `ascender`는 줄 위에서 기준선까지 픽셀.
fn build_input(upm: f64, ppem: f64, ascender: f64, drawn: &[Drawn]) -> DmInput {
    let canvas = drawn.iter().map(|d| d.roi.0.max(d.roi.1)).max().unwrap();
    let mut refs = Vec::with_capacity(drawn.len());
    let mut per = Vec::with_capacity(drawn.len());
    for d in drawn {
        let (ink_x, ink_y, ink_w, ink_h) = ink_box(&d.pixels, d.roi.0);
        let (w, h) = (ink_w + canvas - d.roi.0, ink_h + canvas - d.roi.1);
        let (left, top) = ((canvas - d.roi.0) / 2, (canvas - d.roi.1) / 2);
        let mut padded = vec![255u8; w * h];
        for r in 0..ink_h {
            let src = (ink_y + r) * d.roi.0 + ink_x;
            padded[(top + r) * w + left..][..ink_w].copy_from_slice(&d.pixels[src..src + ink_w]);
        }
        refs.push((d.ch, resize_bilinear(&padded, w, h, IMAGE_SIZE, IMAGE_SIZE)));
        // 이미지 픽셀 u → 붙인 그림 u·(w/128) → 그림 픽셀(글자 원점 기준) − 여백 + 잉크 시작 + 오프셋
        per.push([
            w as f64 / IMAGE_SIZE as f64,
            (ink_x as i64 + d.offset.0 - left as i64) as f64,
            h as f64 / IMAGE_SIZE as f64,
            (ink_y as i64 + d.offset.1 - top as i64) as f64,
        ]);
    }
    let n = per.len() as f64;
    let mean = |k: usize| per.iter().map(|p| p[k]).sum::<f64>() / n;
    let (ax, bx, ay, by) = (mean(0), mean(1), mean(2), mean(3));
    let k = upm / ppem;
    let placement = Placement { x0: bx * k, y0: (ascender - by) * k, sx: ax * k, sy: ay * k };

    // 만들 글자는 쓴 글자가 못 채운 슬롯을 한꺼번에 덮는 최소 음절 계획이다(`coverage::generation_plan`).
    let written: Vec<Syllable> = refs.iter().map(|(ch, _)| Syllable::decompose(*ch as u32).unwrap()).collect();
    let taken = crate::coverage::covered(&written, crate::glyphs::MODEL);
    let targets = crate::coverage::generation_plan(&taken, &written).syllables.iter().map(|s| s.to_char()).collect();
    DmInput { refs, placement, targets }
}

/// 비교용: 한 글자의 중간 단계. 서버 렌더링(Pillow + FreeType)과 단계별로 맞춰 보는 데 쓴다.
#[doc(hidden)]
#[derive(Debug, Clone, PartialEq)]
pub struct Stage {
    pub ch: char,
    pub roi: (usize, usize),
    pub offset: (i64, i64),
    /// 잉크 상자 x·y·너비·높이(그림 상자 안).
    pub ink: (usize, usize, usize, usize),
    /// 그림 상자 회색조.
    pub pixels: Vec<u8>,
}

#[doc(hidden)]
pub fn debug_stages(ttf: &[u8]) -> Result<Vec<Stage>, DmInputError> {
    Ok(draw_all(ttf)?
        .1
        .into_iter()
        .map(|d| Stage { ch: d.ch, roi: d.roi, offset: d.offset, ink: ink_box(&d.pixels, d.roi.0), pixels: d.pixels })
        .collect())
}

/// 폰트의 한글 음절을 모두 그린다(코드 포인트 순). 단순 글리프만 다룬다(`written_font`는 모두 단순 글리프). ((upm, 줄 높이 픽셀), 그림).
fn draw_all(ttf: &[u8]) -> Result<((f64, i64), Vec<Drawn>), DmInputError> {
    let font = FontRef::new(ttf).map_err(font_err)?;
    let upm = f64::from(font.head().map_err(font_err)?.units_per_em());
    let scale = PPEM / upm;
    let ascender = ceil_px(f64::from(font.hhea().map_err(font_err)?.ascender().to_i16()) * scale);
    let hmtx = font.hmtx().map_err(font_err)?;
    let loca = font.loca(None).map_err(font_err)?;
    let glyf = font.glyf().map_err(font_err)?;
    let cmap = font.cmap().map_err(font_err)?;
    let (_, _, subtable) = cmap.best_subtable().ok_or_else(|| DmInputError::Font("cmap 하위 테이블 없음".into()))?;

    let mut drawn = Vec::new();
    for (cp, gid) in subtable.iter() {
        let Some(ch) = char::from_u32(cp).filter(|_| Syllable::decompose(cp).is_some()) else { continue };
        if gid.to_u32() == 0 {
            continue;
        }
        let Ok(Some(Glyph::Simple(g))) = loca.get_glyf(gid, &glyf) else { continue };
        let advance = f64::from(hmtx.advance(gid).unwrap_or(0));
        let mut contours: Vec<Vec<(f64, f64, bool)>> = Vec::new();
        let mut start = 0;
        let points: Vec<_> = g.points().collect();
        for end in g.end_pts_of_contours() {
            let end = end.get() as usize;
            // FreeType처럼 26.6 고정소수점으로 반올림한 좌표
            let q = |v: i16| (f64::from(v) * scale * 64.0).round() / 64.0;
            contours.push(points[start..=end].iter().map(|p| (q(p.x), q(p.y), p.on_curve)).collect());
            start = end + 1;
        }
        if let Some(d) = draw(ch, &contours, round_px(advance * scale), ascender) {
            drawn.push(d);
        }
    }
    drawn.sort_by_key(|d| d.ch);
    if drawn.is_empty() {
        return Err(DmInputError::NoSyllables);
    }
    Ok(((upm, ascender), drawn))
}

fn font_err(e: impl std::fmt::Display) -> DmInputError {
    DmInputError::Font(e.to_string())
}

/// FreeType `PIXEL`: 반 픽셀 올림 반올림.
fn round_px(v: f64) -> i64 {
    (v + 0.5).floor() as i64
}

/// FreeType의 줄 높이(`FT_PIX_CEIL`).
fn ceil_px(v: f64) -> i64 {
    v.ceil() as i64
}

/// Pillow 9.5 `ImageDraw.text((−offset), ch)`로 그림 상자에 그린 것과 같은 자리에 그린다. 잉크가 없으면 `None`.
fn draw(ch: char, contours: &[Vec<(f64, f64, bool)>], advance: i64, ascender: i64) -> Option<Drawn> {
    let pts = contours.iter().flatten();
    let (mut x0, mut x1, mut y0, mut y1) = (f64::MAX, f64::MIN, f64::MAX, f64::MIN);
    for &(x, y, _) in pts {
        (x0, x1, y0, y1) = (x0.min(x), x1.max(x), y0.min(y), y1.max(y));
    }
    if x0 > x1 {
        return None;
    }
    // 제어점 상자(FT_GLYPH_BBOX_PIXELS: 격자로 내림·올림)와 펜 선(0 ~ 전진폭, 기준선)의 합집합
    let x_min = (x0.floor() as i64).min(0);
    let x_max = (x1.ceil() as i64).max(advance);
    let y_min = (y0.floor() as i64).min(0);
    let y_max = (y1.ceil() as i64).max(0);
    // Pillow 9.5 `getsize`는 세로에만 오프셋을 더한다. 그래서 `getsize − getoffset`인 가로는 왼쪽으로 나간 만큼 한 번 더 넓다.
    let roi = ((x_max - 2 * x_min) as usize, (y_max - y_min) as usize);
    let offset = (x_min, ascender - y_max);

    let mut path = BezPath::new();
    for c in contours {
        append_contour(&mut path, c, |x, y| Point::new(x - x_min as f64, y_max as f64 - y));
    }
    let cover = coverage(&path, roi.0, roi.1);
    let pixels: Vec<u8> = cover.iter().map(|&c| 255 - c).collect();
    pixels.iter().any(|&p| p != 255).then_some(Drawn { ch, roi, offset, pixels })
}

/// TrueType 윤곽(곡선 밖 점 사이에는 가운데 곡선 위 점이 있다고 본다)을 2차 곡선 경로로.
fn append_contour(path: &mut BezPath, c: &[(f64, f64, bool)], at: impl Fn(f64, f64) -> Point) {
    let n = c.len();
    if n == 0 {
        return;
    }
    let p = |i: usize| at(c[i % n].0, c[i % n].1);
    let on = |i: usize| c[i % n].2;
    let mid = |i: usize, j: usize| p(i).midpoint(p(j));
    // 시작점: 곡선 위 점, 없으면 첫 두 곡선 밖 점의 가운데
    let first = (0..n).find(|&i| on(i));
    let (start, begin) = match first {
        Some(i) => (p(i), i),
        None => (mid(0, 1), 0),
    };
    path.move_to(start);
    let mut ctrl: Option<Point> = if first.is_none() { Some(p(1)) } else { None };
    let skip = if first.is_none() { 2 } else { 1 };
    for k in skip..=n {
        let i = begin + k;
        let is_last = k == n;
        let pt = if is_last && first.is_none() { None } else { Some(p(i)) };
        match (pt, on(i)) {
            (Some(pt), true) => match ctrl.take() {
                Some(q) => path.quad_to(q, pt),
                None => path.line_to(pt),
            },
            (Some(pt), false) => {
                if let Some(q) = ctrl {
                    path.quad_to(q, q.midpoint(pt));
                }
                ctrl = Some(pt);
            }
            (None, _) => {}
        }
    }
    if let Some(q) = ctrl {
        path.quad_to(q, start);
    }
    path.close_path();
}

/// 넓이 누적 방식의 안티앨리어싱(font-rs 방식, nonzero). 8비트 값은 FreeType smooth와 같게 계산한다.
/// 경로는 상자 안에 있어야 한다(오른쪽 끝 칸의 넓이는 다음 행 첫 칸으로 넘어가지만, 버퍼 전체를 이어서 누적하므로 맞다).
fn coverage(path: &BezPath, w: usize, h: usize) -> Vec<u8> {
    let mut acc = vec![0f64; w * h + 4];
    let (mut last, mut start) = (Point::ZERO, Point::ZERO);
    kurbo::flatten(path.iter(), FLATTEN_TOLERANCE, |el| match el {
        PathEl::MoveTo(p) => (start, last) = (p, p),
        PathEl::LineTo(p) => {
            accumulate_line(&mut acc, w, h, last, p);
            last = p;
        }
        PathEl::ClosePath => {
            accumulate_line(&mut acc, w, h, last, start);
            last = start;
        }
        _ => unreachable!("평탄화 뒤에는 선분만 남는다"),
    });
    let mut sum = 0.0;
    acc[..w * h]
        .iter()
        .map(|a| {
            sum += a;
            // FreeType: 양수 넓이는 내림, 음수는 −넓이를 올림한 뒤 1을 뺀다. 256 이상은 255.
            let v = sum * 256.0;
            let g = if v >= 0.0 { v.floor() } else { (-v).ceil() - 1.0 };
            g.clamp(0.0, 255.0) as u8
        })
        .collect()
}

/// 선분 하나의 부호 있는 넓이를 칸마다 더한다(font-rs `draw_line`). y 아래 방향, 0 ≤ x ≤ w.
fn accumulate_line(acc: &mut [f64], w: usize, h: usize, p0: Point, p1: Point) {
    if (p0.y - p1.y).abs() <= f64::EPSILON {
        return;
    }
    let (dir, p0, p1) = if p0.y < p1.y { (1.0, p0, p1) } else { (-1.0, p1, p0) };
    let dxdy = (p1.x - p0.x) / (p1.y - p0.y);
    let mut x = p0.x;
    if p0.y < 0.0 {
        x -= p0.y * dxdy;
    }
    for y in (p0.y.max(0.0) as usize)..h.min(p1.y.ceil() as usize) {
        let line = y * w;
        let dy = ((y + 1) as f64).min(p1.y) - (y as f64).max(p0.y);
        let xnext = x + dxdy * dy;
        let d = dy * dir;
        let (x0, x1) = if x < xnext { (x, xnext) } else { (xnext, x) };
        let x0floor = x0.floor();
        let x0i = x0floor as usize;
        let x1ceil = x1.ceil();
        let x1i = x1ceil as usize;
        if x1i <= x0i + 1 {
            let xmf = 0.5 * (x + xnext) - x0floor;
            acc[line + x0i] += d - d * xmf;
            acc[line + x0i + 1] += d * xmf;
        } else {
            let s = (x1 - x0).recip();
            let x0f = x0 - x0floor;
            let a0 = 0.5 * s * (1.0 - x0f) * (1.0 - x0f);
            let x1f = x1 - x1ceil + 1.0;
            let am = 0.5 * s * x1f * x1f;
            acc[line + x0i] += d * a0;
            if x1i == x0i + 2 {
                acc[line + x0i + 1] += d * (1.0 - a0 - am);
            } else {
                let a1 = s * (1.5 - x0f);
                acc[line + x0i + 1] += d * (a1 - a0);
                for xi in x0i + 2..x1i - 1 {
                    acc[line + xi] += d * s;
                }
                let a2 = a1 + (x1i - x0i - 3) as f64 * s;
                acc[line + x1i - 1] += d * (1.0 - a2 - am);
            }
            acc[line + x1i] += d * am;
        }
        x = xnext;
    }
}

/// 잉크(255가 아닌 픽셀)가 있는 열·행의 상자 (x, y, 너비, 높이).
fn ink_box(pixels: &[u8], w: usize) -> (usize, usize, usize, usize) {
    let h = pixels.len() / w;
    let (mut x0, mut x1, mut y0, mut y1) = (w, 0, h, 0);
    for r in 0..h {
        for c in 0..w {
            if pixels[r * w + c] != 255 {
                (x0, x1, y0, y1) = (x0.min(c), x1.max(c), y0.min(r), y1.max(r));
            }
        }
    }
    (x0, y0, x1 - x0 + 1, y1 - y0 + 1)
}

/// Pillow 9.5 `Image.resize(BILINEAR)`(L 모드): 줄일 때 필터 폭을 늘리는 삼각 필터, 22비트 고정소수점, 가로 먼저.
fn resize_bilinear(src: &[u8], w: usize, h: usize, out_w: usize, out_h: usize) -> Vec<u8> {
    resize_pillow(src, w, h, out_w, out_h, Filter::Bilinear)
}

/// 리사이즈 필터(Pillow 9.5와 같은 정의).
#[derive(Clone, Copy)]
pub(crate) enum Filter {
    Bilinear,
    /// `Image.resize`의 기본값(a = −0.5).
    Bicubic,
}

impl Filter {
    fn support(self) -> f64 {
        match self {
            Filter::Bilinear => 1.0,
            Filter::Bicubic => 2.0,
        }
    }

    fn weight(self, t: f64) -> f64 {
        match self {
            Filter::Bilinear => {
                if t < 1.0 {
                    1.0 - t
                } else {
                    0.0
                }
            }
            Filter::Bicubic => {
                const A: f64 = -0.5;
                if t < 1.0 {
                    ((A + 2.0) * t - (A + 3.0)) * t * t + 1.0
                } else if t < 2.0 {
                    (((t - 5.0) * t + 8.0) * t - 4.0) * A
                } else {
                    0.0
                }
            }
        }
    }
}

/// Pillow 9.5 `Image.resize`(L 모드, 줄일 때 필터 폭을 늘림, 22비트 고정소수점, 가로 먼저).
pub(crate) fn resize_pillow(src: &[u8], w: usize, h: usize, out_w: usize, out_h: usize, filter: Filter) -> Vec<u8> {
    const PRECISION_BITS: u32 = 32 - 8 - 2;
    let coeffs = |in_size: usize, out_size: usize| -> Vec<(usize, Vec<i64>)> {
        let scale = in_size as f64 / out_size as f64;
        let filterscale = scale.max(1.0);
        let support = filter.support() * filterscale;
        (0..out_size)
            .map(|xx| {
                let center = (xx as f64 + 0.5) * scale;
                let ss = 1.0 / filterscale;
                let xmin = ((center - support + 0.5) as i64).max(0) as usize;
                let xmax = ((center + support + 0.5) as i64).min(in_size as i64) as usize;
                let mut k: Vec<f64> =
                    (xmin..xmax).map(|x| filter.weight(((x as f64 - center + 0.5) * ss).abs())).collect();
                let ww: f64 = k.iter().sum();
                if ww != 0.0 {
                    k.iter_mut().for_each(|v| *v /= ww);
                }
                let one = f64::from(1u32 << PRECISION_BITS);
                let kk =
                    k.iter().map(|&v| if v < 0.0 { (-0.5 + v * one) as i64 } else { (0.5 + v * one) as i64 }).collect();
                (xmin, kk)
            })
            .collect()
    };
    let clip8 = |v: i64| -> u8 {
        if v >= (1i64 << PRECISION_BITS << 8) {
            255
        } else if v <= 0 {
            0
        } else {
            (v >> PRECISION_BITS) as u8
        }
    };
    let half = 1i64 << (PRECISION_BITS - 1);
    let mut tmp = src.to_vec();
    let mut tw = w;
    if out_w != w {
        let kx = coeffs(w, out_w);
        tmp = vec![0u8; out_w * h];
        for y in 0..h {
            for (xx, (xmin, k)) in kx.iter().enumerate() {
                let s = k.iter().enumerate().map(|(i, &c)| i64::from(src[y * w + xmin + i]) * c).sum::<i64>();
                tmp[y * out_w + xx] = clip8(half + s);
            }
        }
        tw = out_w;
    }
    if out_h == h {
        return tmp;
    }
    let ky = coeffs(h, out_h);
    let mut out = vec![0u8; tw * out_h];
    for (yy, (ymin, k)) in ky.iter().enumerate() {
        for x in 0..tw {
            let s = k.iter().enumerate().map(|(i, &c)| i64::from(tmp[(ymin + i) * tw + x]) * c).sum::<i64>();
            out[yy * tw + x] = clip8(half + s);
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn coverage_fills_square_exactly() {
        let mut p = BezPath::new();
        p.move_to((1.0, 1.0));
        p.line_to((3.0, 1.0));
        p.line_to((3.0, 3.0));
        p.line_to((1.0, 3.0));
        p.close_path();
        let c = coverage(&p, 4, 4);
        assert_eq!(c[4 + 1], 255);
        assert_eq!(c[0], 0);
        assert_eq!(c[3 * 4 + 3], 0);
    }

    #[test]
    fn resize_keeps_flat_image() {
        let src = vec![200u8; 300 * 250];
        assert!(resize_bilinear(&src, 300, 250, 128, 128).iter().all(|&v| v == 200));
    }
}
