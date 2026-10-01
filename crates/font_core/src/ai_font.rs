//! AI 생성(공개 DM-Font) 폰트(TODO 0단계, ML_PLAN 「앱 먼저」).
//!
//! 1. 쓴 참고 글자를 쓴 그대로 TTF로 만든다(`written_font`). 서버는 이 파일을 학습 데이터와 같은 방식으로 그린다
//!    (`ml/server/dmfont_server.py`: 글자 외곽 상자를 잘라 폰트 전체 최대 크기의 정사각형 가운데에 두고 128×128로 줄인다).
//! 2. 서버가 돌려준 글자 이미지(`parse_images`)를 윤곽으로 바꿔(`trace`) TTF를 만든다(`build`).
//!
//! 공개 코드의 렌더링은 가로를 글자마다 다르게 늘린다(서버 `geometry` 참고). 이미지를 폰트 좌표로 되돌리는 변환은
//! 서버가 참고 글자로 계산해 응답 머리에 넣고(`Placement`), 여기서는 그대로 쓴다.

use std::collections::{BTreeMap, BTreeSet};

use ink_contract::Stroke;

use crate::{
    coverage::{slots, Slot},
    glyphs::{components, AiPiece, MODEL},
    jamo::Syllable,
    outline::{stroke_outline, EmBox, Outline},
    redraw::redraw,
    split::split,
    trace::trace,
    ttf::{build_font, validate, version_string, FontSpec, GlyphShape, GlyphSpec, TtfError},
};

/// 서버 응답 머리. `ml/server/dmfont_server.py`의 `MAGIC`과 같다.
pub const MAGIC: &[u8; 4] = b"DMF1";
/// 윤곽 단순화 허용 오차와 버릴 잡티 넓이(픽셀 단위, 128px 이미지 기준).
const TRACE_TOLERANCE: f64 = 0.35;
const MIN_AREA: f64 = 3.0;

#[derive(Debug, thiserror::Error)]
pub enum AiFontError {
    /// 쓴 음절이 없거나, 서버가 만든 글자가 하나도 윤곽이 되지 않았다.
    #[error("만들 수 있는 글자가 없음")]
    NothingToMap,
    #[error("서버 응답 형식 오류: {0}")]
    Format(String),
    #[error(transparent)]
    Ttf(#[from] TtfError),
}

/// 음절마다 마지막 표본의 윤곽(코드 포인트 순). 같은 음절을 여러 번 썼으면 획 순서상 나중 표본을 남긴다.
pub fn written_outlines(strokes: &[Stroke], em: EmBox) -> BTreeMap<char, Outline> {
    let mut samples: BTreeMap<u32, (String, Outline)> = BTreeMap::new();
    for s in strokes {
        let entry = samples.entry(s.syllable).or_insert_with(|| (s.sample_id.clone(), Outline::default()));
        if entry.0 != s.sample_id {
            *entry = (s.sample_id.clone(), Outline::default());
        }
        entry.1.extend(stroke_outline(s, em));
    }
    samples
        .into_iter()
        .filter_map(|(cp, (_, outline))| {
            let ch = char::from_u32(cp).filter(|_| Syllable::decompose(cp).is_some())?;
            (!outline.is_empty()).then_some((ch, outline))
        })
        .collect()
}

/// 쓴 음절을 조합하지 않고 표본마다 그 표본의 획만 그린 TTF.
pub fn written_font(strokes: &[Stroke], family: &str, revision: u64) -> Result<Vec<u8>, AiFontError> {
    let em = EmBox::DEFAULT;
    let glyphs: Vec<GlyphSpec> = written_outlines(strokes, em)
        .into_iter()
        .map(|(ch, outline)| GlyphSpec { ch: Some(ch), advance: em.units_per_em, shape: GlyphShape::Simple(outline) })
        .collect();
    if glyphs.is_empty() {
        return Err(AiFontError::NothingToMap);
    }
    Ok(build_font(&FontSpec { family: family.to_owned(), version: version_string(revision), em, glyphs })?)
}

/// 이미지 픽셀(y 아래) → 폰트 단위(y 위): x = `x0` + 픽셀 x·`sx`, y = `y0` − 픽셀 y·`sy`.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Placement {
    pub x0: f64,
    pub y0: f64,
    pub sx: f64,
    pub sy: f64,
}

/// 서버가 만든 글자 이미지들. 이미지는 한 변 `size`의 행 우선 회색조(0 검정)다.
pub struct GlyphImages {
    pub size: usize,
    pub placement: Placement,
    pub glyphs: Vec<(char, Vec<u8>)>,
}

/// 응답 형식: `MAGIC`, 한 변(u16), 변환 `Placement`(f32 `x0 y0 sx sy`), 글자 수(u32), 글자마다 코드 포인트(u32)와
/// `한 변²` 바이트. 모두 little-endian.
pub fn parse_images(bytes: &[u8]) -> Result<GlyphImages, AiFontError> {
    let bad = |m: &str| AiFontError::Format(m.to_owned());
    let rest = bytes.strip_prefix(MAGIC.as_slice()).ok_or_else(|| bad("머리 없음"))?;
    let (size, rest) = rest.split_at_checked(2).ok_or_else(|| bad("짧음"))?;
    let size = u16::from_le_bytes(size.try_into().unwrap()) as usize;
    let (head, rest) = rest.split_at_checked(16).ok_or_else(|| bad("짧음"))?;
    let f = |k: usize| f32::from_le_bytes(head[4 * k..4 * k + 4].try_into().unwrap()) as f64;
    let placement = Placement { x0: f(0), y0: f(1), sx: f(2), sy: f(3) };
    let finite = [placement.x0, placement.y0, placement.sx, placement.sy].iter().all(|v| v.is_finite());
    if !(finite && placement.sx > 0.0 && placement.sy > 0.0) {
        return Err(bad("변환 값 오류"));
    }
    let (count, mut rest) = rest.split_at_checked(4).ok_or_else(|| bad("짧음"))?;
    let count = u32::from_le_bytes(count.try_into().unwrap()) as usize;
    if size == 0 || rest.len() != count * (4 + size * size) {
        return Err(bad("길이가 글자 수와 맞지 않음"));
    }
    let mut glyphs = Vec::with_capacity(count);
    for _ in 0..count {
        let (cp, pixels);
        (cp, rest) = rest.split_at(4);
        (pixels, rest) = rest.split_at(size * size);
        let cp = u32::from_le_bytes(cp.try_into().unwrap());
        let ch =
            char::from_u32(cp).filter(|_| Syllable::decompose(cp).is_some()).ok_or_else(|| bad("한글 음절 아님"))?;
        glyphs.push((ch, pixels.to_vec()));
    }
    Ok(GlyphImages { size, placement, glyphs })
}

pub struct AiFont {
    pub ttf: Vec<u8>,
    /// cmap에 매핑한 음절(코드 포인트 순).
    pub mapped: Vec<char>,
}

/// 글자 이미지 하나 → 폰트 단위 윤곽. 잡티만 있으면 `None`.
pub fn glyph_outline(pixels: &[u8], size: usize, at: Placement) -> Option<Outline> {
    let contours: Vec<Vec<(f64, f64)>> = trace(pixels, size, TRACE_TOLERANCE, MIN_AREA)
        .into_iter()
        .map(|c| c.into_iter().map(|(x, y)| ((at.x0 + x * at.sx).round(), (at.y0 - y * at.sy).round())).collect())
        .collect();
    (!contours.is_empty()).then(|| Outline::polygon(&contours))
}

/// 쓴 획의 펜 지름 중앙값(폰트 단위). 획이 없으면 `None`이고 조각은 AI가 그린 굵기 그대로 쓴다.
fn pen_width(strokes: &[Stroke], em: EmBox) -> Option<f64> {
    let mut w: Vec<f64> = strokes.iter().map(|s| s.tool.nominal_width * em.units_per_em as f64).collect();
    w.sort_by(f64::total_cmp);
    w.get(w.len() / 2).copied().filter(|&v| v > 0.0)
}

/// AI 음절 이미지에서 떼어 슬롯을 채울 조각을 고른다(`glyphs::generate_with_ai`의 입력).
/// 쓴 획이 이미 채운 슬롯은 건너뛰고, 나머지 슬롯마다 이미지 순서로 처음 나오는 후보를 쓴다.
/// 쓴 획이 있으면 조각은 그 펜 굵기로 다시 그린다(`redraw`).
///
/// 후보를 받아들이는 기준은 지금 떼기의 `clean`(다른 역할과 안 붙음)뿐이다. 자모 분류기(M4)가 나오면 이 판정만 바꾼다.
pub fn ai_pieces(images: &GlyphImages, strokes: &[Stroke]) -> Vec<AiPiece> {
    let mut taken: BTreeSet<Slot> = components(strokes, MODEL, EmBox::DEFAULT).into_keys().collect();
    let pen = pen_width(strokes, EmBox::DEFAULT);
    let mut out = Vec::new();
    for (ch, pixels) in &images.glyphs {
        let Some(syllable) = Syllable::decompose(*ch as u32) else { continue };
        let wanted = slots(syllable, MODEL);
        if wanted.iter().all(|s| taken.contains(s)) {
            continue;
        }
        let Some(cut) = split(pixels, images.size, *ch) else { continue };
        for (slot, (clean, piece)) in wanted.into_iter().zip(cut.clean.iter().zip(&cut.pieces)) {
            if !clean || taken.contains(&slot) {
                continue;
            }
            let ink = match pen {
                Some(width) => redraw(piece, images.size, images.placement, width),
                None => piece.iter().map(|&on| if on { 0 } else { 255 }).collect(),
            };
            if let Some(outline) = glyph_outline(&ink, images.size, images.placement) {
                taken.insert(slot);
                out.push(AiPiece { slot, outline, source: ch.to_string() });
            }
        }
    }
    out
}

/// 글자마다 윤곽을 딴다. 글자끼리 독립이라 코어 수만큼 나눠 병렬로 돈다(순서는 입력 순서 그대로).
fn trace_all(images: &GlyphImages) -> Vec<(char, Outline)> {
    let threads = std::thread::available_parallelism().map_or(1, |n| n.get()).min(8);
    let chunk = images.glyphs.len().div_ceil(threads).max(1);
    std::thread::scope(|scope| {
        let handles: Vec<_> = images
            .glyphs
            .chunks(chunk)
            .map(|part| {
                scope.spawn(move || {
                    part.iter()
                        .filter_map(|(ch, pixels)| Some((*ch, glyph_outline(pixels, images.size, images.placement)?)))
                        .collect::<Vec<_>>()
                })
            })
            .collect();
        handles.into_iter().flat_map(|h| h.join().expect("윤곽 따기 스레드")).collect()
    })
}

/// 글자 이미지를 윤곽으로 바꿔 TTF를 만들고 검증한다. 윤곽이 하나도 안 나온 글자는 넣지 않는다.
pub fn build(images: &GlyphImages, family: &str, revision: u64) -> Result<AiFont, AiFontError> {
    let em = EmBox::DEFAULT;
    let mut glyphs = trace_all(images);
    glyphs.sort_by_key(|(ch, _)| *ch);
    glyphs.dedup_by_key(|(ch, _)| *ch);
    if glyphs.is_empty() {
        return Err(AiFontError::NothingToMap);
    }
    let mapped: Vec<char> = glyphs.iter().map(|(ch, _)| *ch).collect();
    let spec = FontSpec {
        family: family.to_owned(),
        version: version_string(revision),
        em,
        glyphs: glyphs
            .into_iter()
            .map(|(ch, o)| GlyphSpec { ch: Some(ch), advance: em.units_per_em, shape: GlyphShape::Simple(o) })
            .collect(),
    };
    let ttf = build_font(&spec)?;
    if validate(&ttf)?.mapped != mapped {
        return Err(TtfError::Invalid("cmap이 만든 음절과 다름".into()).into());
    }
    Ok(AiFont { ttf, mapped })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::raster::{rasterize, Mask};

    fn blob(size: u16, at: Placement, glyphs: &[(char, Vec<u8>)]) -> Vec<u8> {
        let mut out = MAGIC.to_vec();
        out.extend(size.to_le_bytes());
        for v in [at.x0, at.y0, at.sx, at.sy] {
            out.extend((v as f32).to_le_bytes());
        }
        out.extend((glyphs.len() as u32).to_le_bytes());
        for (ch, px) in glyphs {
            out.extend((*ch as u32).to_le_bytes());
            out.extend(px);
        }
        out
    }

    /// 128px 이미지를 em 상자 전체(가로 0..1000, 세로 −120..880)에 편다.
    const EM_WIDE: Placement = Placement { x0: 0.0, y0: 880.0, sx: 1000.0 / 128.0, sy: 1000.0 / 128.0 };

    /// 한 변 128 이미지: 가운데 고리(ㅇ).
    fn ring() -> Vec<u8> {
        (0..128 * 128)
            .map(|k| {
                let (x, y) = ((k % 128) as f64 + 0.5, (k / 128) as f64 + 0.5);
                let r = ((x - 64.0).powi(2) + (y - 64.0).powi(2)).sqrt();
                if (30.0..44.0).contains(&r) {
                    0
                } else {
                    255
                }
            })
            .collect()
    }

    #[test]
    fn parse_rejects_truncated_and_non_syllables() {
        let ok = blob(2, EM_WIDE, &[('가', vec![0; 4])]);
        assert_eq!(parse_images(&ok).unwrap().glyphs.len(), 1);
        assert!(parse_images(&ok[..ok.len() - 1]).is_err());
        assert!(parse_images(&blob(2, EM_WIDE, &[('A', vec![0; 4])])).is_err());
        assert!(parse_images(b"XXXX").is_err());
    }

    #[test]
    fn built_glyph_matches_image_and_keeps_counter() {
        // 거친 래스터로 칠한 윤곽이 이미지를 64칸으로 줄인 것과 같은지 본다.
        let em = EmBox::DEFAULT;
        let images = parse_images(&blob(128, EM_WIDE, &[('앙', ring())])).unwrap();
        assert_eq!(images.placement, EM_WIDE);
        let font = build(&images, "T", 1).unwrap();
        assert_eq!(font.mapped, vec!['앙']);

        let path = glyph_outline(&images.glyphs[0].1, 128, EM_WIDE).unwrap().path;
        let traced = rasterize(&path, em);
        let expected = mask_of(&ring());
        assert!(traced.f1(&expected) > 0.98, "F1 {}", traced.f1(&expected));
        let center = rasterize(
            &Outline::polygon(&[vec![(490.0, 390.0), (510.0, 390.0), (510.0, 370.0), (490.0, 370.0)]]).path,
            em,
        );
        assert!(center.count() > 0 && traced.overlap(&center) == 0, "가운데 구멍이 막힘");
    }

    /// 128px 이미지를 64칸 마스크로(칸 중심에 가장 가까운 픽셀).
    fn mask_of(px: &[u8]) -> Mask {
        let mut contours = Vec::new();
        for r in 0..64 {
            for c in 0..64 {
                if px[(2 * r + 1) * 128 + 2 * c + 1] < 128 {
                    let (x, y) = (c as f64 * 1000.0 / 64.0, 880.0 - r as f64 * 1000.0 / 64.0);
                    let d = 1000.0 / 64.0;
                    contours.push(vec![(x, y), (x + d, y), (x + d, y - d), (x, y - d)]);
                }
            }
        }
        rasterize(&Outline::polygon(&contours).path, EmBox::DEFAULT)
    }
}
