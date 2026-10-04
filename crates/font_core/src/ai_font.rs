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
    consensus::{agreement, decide, Decision, Thresholds},
    coverage::{
        covered, generation_plan, plan_sources, review_plan, rewrite_list, rewrite_slot_list, slot_by_id, slots,
        CandidatePlan, Slot,
    },
    glyphs::{slot_samples, taken_slots, AiPiece, MODEL},
    jamo::Syllable,
    outline::{stroke_outline, EmBox, Outline},
    split::{pieces_from_bits, split},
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
    traced_outline(pixels, size, at, TRACE_TOLERANCE, MIN_AREA)
}

/// `glyph_outline`의 따기 허용 오차(픽셀)와 잡티 면적(픽셀²)을 정한다. 이미지 해상도에 맞춰 호출 쪽이 고른다.
pub(crate) fn traced_outline(
    pixels: &[u8],
    size: usize,
    at: Placement,
    tolerance: f64,
    min_area: f64,
) -> Option<Outline> {
    let contours: Vec<Vec<(f64, f64)>> = trace(pixels, size, tolerance, min_area)
        .into_iter()
        .map(|c| c.into_iter().map(|(x, y)| ((at.x0 + x * at.sx).round(), (at.y0 - y * at.sy).round())).collect())
        .collect();
    (!contours.is_empty()).then(|| Outline::polygon(&contours))
}

/// AI 음절 이미지에서 떼어 슬롯을 채울 조각을 고른다(`glyphs::generate_with_ai`의 입력).
/// 쓴 획이 이미 채운 슬롯은 건너뛰고, 나머지 슬롯마다 이미지 순서로 처음 나오는 후보를 쓴다.
/// 조각은 AI가 그린 굵기 그대로 쓴다(AI는 입력 굵기를 따라 그리므로 입력이 쓴 굵기다, ML_PLAN 「입력 굵기와 출력 굵기」).
///
/// 후보를 받아들이는 기준은 지금 떼기의 `clean`(다른 역할과 안 붙음)뿐이다. 자모 분류기(M4)가 나오면 이 판정만 바꾼다.
pub fn ai_pieces(images: &GlyphImages, strokes: &[Stroke]) -> Vec<AiPiece> {
    let mut taken = taken_slots(strokes, MODEL);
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
            let ink: Vec<u8> = piece.iter().map(|&on| if on { 0 } else { 255 }).collect();
            if let Some(outline) = glyph_outline(&ink, images.size, images.placement) {
                taken.insert(slot);
                out.push(AiPiece { slot, outline, source: ch.to_string() });
            }
        }
    }
    out
}

/// 분할 모델로 조각을 떼는 방식의 설정. 값은 사람 라벨로 정한다(`ml/handwriting/pq_slot_decide.py`).
#[derive(Debug, Clone, Copy)]
pub struct SegConfig {
    /// 슬롯마다 분할할 후보 음절 수 상한.
    pub k: usize,
    /// 일치도를 잴 때 조각을 굵히는 픽셀 수.
    pub dilate: usize,
    pub thresholds: Thresholds,
    /// 후보가 하나뿐인 슬롯(일치도를 못 잼)도 그 조각을 쓴다. 라벨 표본에서 불량률이 낮았다(3.3%, 30개).
    pub use_single: bool,
}

/// 조각 잉크가 이보다 적으면 후보로 치지 않는다(`ml/handwriting/pq_slot_lib.py`의 `MIN_PX`).
const MIN_PIECE_PIXELS: usize = 20;

/// 쓴 획이 채우지 않은 슬롯마다 분할할 후보 음절(이미지 순서에서 고르게 `k`개). 슬롯 → (역할 번호, 음절) 목록.
fn seg_slot_candidates(images: &GlyphImages, strokes: &[Stroke], k: usize) -> BTreeMap<Slot, Vec<(usize, char)>> {
    let taken = taken_slots(strokes, MODEL);
    let mut all: BTreeMap<Slot, Vec<(usize, char)>> = BTreeMap::new();
    for (ch, _) in &images.glyphs {
        let Some(syllable) = Syllable::decompose(*ch as u32) else { continue };
        for (role, slot) in slots(syllable, MODEL).into_iter().enumerate() {
            if !taken.contains(&slot) {
                all.entry(slot).or_default().push((role, *ch));
            }
        }
    }
    for list in all.values_mut() {
        if list.len() > k {
            let n = list.len();
            *list = (0..k).map(|i| list[i * n / k]).collect();
        }
    }
    all
}

/// 분할 모델에 돌릴 음절(슬롯마다 후보 `k`개, 슬롯끼리 겹치면 한 번). 입력은 `seg_input`으로 음절마다 따로 만든다(전부 한꺼번에 들지 않게).
pub fn seg_plan(images: &GlyphImages, strokes: &[Stroke], k: usize) -> Vec<char> {
    let chars: BTreeSet<char> =
        seg_slot_candidates(images, strokes, k).into_values().flatten().map(|(_, c)| c).collect();
    images.glyphs.iter().map(|(c, _)| *c).filter(|c| chars.contains(c)).collect()
}

/// 슬롯을 채우기로 고른 조각: 떼어 온 음절과 역할(그 음절의 슬롯 순서), 조각 마스크.
#[derive(Debug, Clone, PartialEq)]
pub struct SegChoice {
    pub ch: char,
    pub role: usize,
    pub piece: Vec<bool>,
}

pub struct SegResult {
    pub pieces: Vec<AiPiece>,
    /// 믿을 수 없어 써 달라고 할 슬롯.
    pub ask: Vec<Slot>,
    /// 고른 조각. 고치기에서 같은 조각으로 다시 만들려고 보관한다(`encode_choices`).
    pub chosen: Vec<SegChoice>,
}

/// 고른 조각을 슬롯을 채울 윤곽으로 만든다. AI가 그린 굵기 그대로다.
fn choice_piece(c: &SegChoice, slot: Slot, images: &GlyphImages) -> Option<AiPiece> {
    let ink: Vec<u8> = c.piece.iter().map(|&on| if on { 0 } else { 255 }).collect();
    glyph_outline(&ink, images.size, images.placement).map(|outline| AiPiece {
        slot,
        outline,
        source: c.ch.to_string(),
    })
}

/// 보관한 조각(`SegResult::chosen`)으로 다시 만든다. 지금 쓴 획이 채운 슬롯은 건너뛴다. 모델도 일치도 판정도 다시 하지 않으므로
/// 처음에 믿지 못해 버린 슬롯은 그대로 비어 있다.
pub fn pieces_from_choices(images: &GlyphImages, strokes: &[Stroke], choices: &[SegChoice]) -> Vec<AiPiece> {
    let mut taken = taken_slots(strokes, MODEL);
    let mut out = Vec::new();
    for c in choices {
        let Some(slot) = Syllable::decompose(c.ch as u32).and_then(|s| slots(s, MODEL).get(c.role).copied()) else {
            continue;
        };
        if taken.contains(&slot) {
            continue;
        }
        if let Some(piece) = choice_piece(c, slot, images) {
            taken.insert(slot);
            out.push(piece);
        }
    }
    out
}

/// (앱은 쓰지 않는 옛 경로, `ai_pieces_plan`이 대체) `ai_pieces`의 분할 모델 판: 슬롯마다 후보 조각의 일치도가 기준 이상이면 중앙값 후보 조각을 쓰고, 아니면 쓴다고 돌려준다.
/// `masks`는 `seg_plan`의 음절마다 모델 출력의 역할 마스크(`split::pieces_from_bits` 형식).
pub fn ai_pieces_seg(
    images: &GlyphImages,
    strokes: &[Stroke],
    masks: &BTreeMap<char, Vec<u8>>,
    cfg: SegConfig,
) -> SegResult {
    let pixels: BTreeMap<char, &Vec<u8>> = images.glyphs.iter().map(|(c, p)| (*c, p)).collect();
    let mut res = SegResult { pieces: Vec::new(), ask: Vec::new(), chosen: Vec::new() };
    for (slot, cands) in seg_slot_candidates(images, strokes, cfg.k) {
        let mut found: Vec<SegChoice> = Vec::new();
        for (role, ch) in cands {
            let (Some(px), Some(bits)) = (pixels.get(&ch), masks.get(&ch)) else { continue };
            let Some(pieces) = pieces_from_bits(px, images.size, bits) else { continue };
            let piece = pieces.into_iter().nth(role).filter(|p| p.iter().filter(|&&b| b).count() >= MIN_PIECE_PIXELS);
            found.extend(piece.map(|piece| SegChoice { ch, role, piece }));
        }
        let pieces: Vec<Vec<bool>> = found.iter().map(|c| c.piece.clone()).collect();
        let a = agreement(&pieces, images.size, cfg.dilate);
        let decision = match (&a, found.len()) {
            (None, 1) if cfg.use_single => Decision::Use(0),
            _ => decide(a.as_ref(), cfg.thresholds),
        };
        let Decision::Use(i) = decision else {
            res.ask.push(slot);
            continue;
        };
        match choice_piece(&found[i], slot, images) {
            Some(piece) => {
                res.pieces.push(piece);
                res.chosen.push(found.swap_remove(i));
            }
            None => res.ask.push(slot),
        }
    }
    res
}

/// 쓴 획으로 정한 AI 생성 계획과 쓴 음절. 생성(`dm_input`)·조각 떼기·검수가 같은 계획을 보도록 한 곳에서 만든다.
fn plan_for(strokes: &[Stroke]) -> (CandidatePlan, Vec<Syllable>) {
    let mut written: Vec<Syllable> = strokes.iter().filter_map(|s| Syllable::decompose(s.syllable)).collect();
    written.sort_by_key(|s| s.codepoint());
    written.dedup_by_key(|s| s.codepoint());
    // 생성(`dm_input`)은 쓴 글자 TTF만 보므로 쓴 음절의 슬롯을 모두 채워졌다고 센다. 계획이 같아야 만든 이미지에 출처 음절이 있다.
    (generation_plan(&covered(&written, MODEL), &written), written)
}

/// 계획 방식으로 분할 모델에 돌릴 음절(AI가 만든 음절 중 계획에 든 것, 계획 순서).
pub fn plan_seg_chars(images: &GlyphImages, strokes: &[Stroke]) -> Vec<char> {
    let (plan, _) = plan_for(strokes);
    let made: BTreeSet<char> = images.glyphs.iter().map(|(c, _)| *c).collect();
    plan.syllables.iter().map(|s| s.to_char()).filter(|c| made.contains(c)).collect()
}

/// 계획 방식의 조각 고르기: 쓴 글자가 못 채운 슬롯마다 계획이 정한 음절(출처 하나)에서 떼어 낸 조각을 그대로 쓴다. 일치도 판정은 없고
/// 사용자 검수가 대신한다. 조각을 못 뗀 슬롯은 `ask`에 담는다. `masks`는 `plan_seg_chars`의 음절마다 모델 출력이다.
pub fn ai_pieces_plan(images: &GlyphImages, strokes: &[Stroke], masks: &BTreeMap<char, Vec<u8>>) -> SegResult {
    let (plan, _) = plan_for(strokes);
    let pixels: BTreeMap<char, &Vec<u8>> = images.glyphs.iter().map(|(c, p)| (*c, p)).collect();
    let mut cut: BTreeMap<char, Option<Vec<Vec<bool>>>> = BTreeMap::new();
    let mut res = SegResult { pieces: Vec::new(), ask: Vec::new(), chosen: Vec::new() };
    // 쓴 음절이 역할 하나를 건너뛰면 그 슬롯은 쓴 획도 계획도 덮지 않는다. 비어 있다고 알린다.
    let written = taken_slots(strokes, MODEL);
    let sources = plan_sources(&plan);
    res.ask.extend(
        crate::coverage::universe(MODEL).into_iter().filter(|s| !written.contains(s) && !sources.contains_key(s)),
    );
    for (&slot, &source) in &sources {
        let ch = source.to_char();
        let role = slots(source, MODEL).iter().position(|&x| x == slot);
        let pieces = cut.entry(ch).or_insert_with(|| match (pixels.get(&ch), masks.get(&ch)) {
            (Some(px), Some(bits)) => pieces_from_bits(px, images.size, bits),
            _ => None,
        });
        let piece = role
            .and_then(|r| pieces.as_ref()?.get(r).cloned().map(|p| (r, p)))
            .filter(|(_, p)| p.iter().filter(|&&b| b).count() >= MIN_PIECE_PIXELS);
        let Some((role, piece)) = piece else {
            res.ask.push(slot);
            continue;
        };
        let choice = SegChoice { ch, role, piece };
        match choice_piece(&choice, slot, images) {
            Some(p) => {
                res.pieces.push(p);
                res.chosen.push(choice);
            }
            None => res.ask.push(slot),
        }
    }
    res
}

/// 사용자에게 보여 줄 검수 글자(`coverage::review_plan`).
pub fn review_chars(strokes: &[Stroke]) -> Vec<char> {
    let (plan, written) = plan_for(strokes);
    review_plan(&plan, &written).into_iter().map(|s| s.to_char()).collect()
}

/// 검수에서 잘못이라고 고른 글자의 슬롯 조각을 만든 음절, 곧 다시 쓸 글자(`coverage::rewrite_list`).
pub fn rewrite_chars(strokes: &[Stroke], touched: &[char]) -> Vec<char> {
    let (plan, _) = plan_for(strokes);
    let touched: Vec<Syllable> = touched.iter().filter_map(|&c| Syllable::decompose(c as u32)).collect();
    rewrite_list(&touched, &plan_sources(&plan), &written_from(strokes)).into_iter().map(|s| s.to_char()).collect()
}

/// 검수에서 고른 조각(슬롯 번호, `coverage::slot_id`)만 만든 음절, 곧 다시 쓸 글자. 글자 단위(`rewrite_chars`)와 달리 고르지 않은
/// 부분의 출처는 넣지 않는다. 출처를 모르는 슬롯은 그 슬롯을 가진 검수 글자 자신을 쓴다.
pub fn rewrite_chars_for_slots(strokes: &[Stroke], slot_ids: &[u32]) -> Vec<char> {
    let (plan, written) = plan_for(strokes);
    let review = review_plan(&plan, &written);
    let picked: Vec<(Slot, Option<Syllable>)> = slot_ids
        .iter()
        .filter_map(|&id| {
            let slot = slot_by_id(id)?;
            Some((slot, review.iter().copied().find(|s| slots(*s, MODEL).contains(&slot))))
        })
        .collect();
    rewrite_slot_list(&picked, &plan_sources(&plan), &written_from(strokes)).into_iter().map(|s| s.to_char()).collect()
}

/// 쓴 슬롯 → 그 슬롯의 윤곽을 낸 표본의 음절.
fn written_from(strokes: &[Stroke]) -> BTreeMap<Slot, Syllable> {
    let by_sample: BTreeMap<&str, Syllable> =
        strokes.iter().filter_map(|s| Some((s.sample_id.as_str(), Syllable::decompose(s.syllable)?))).collect();
    slot_samples(strokes, MODEL)
        .into_iter()
        .filter_map(|(slot, sample)| Some((slot, *by_sample.get(sample.as_str())?)))
        .collect()
}

const SEG_MAGIC: &[u8; 4] = b"SEGP";

/// 응답 바이트의 FNV-1a 64. 보관한 조각이 어느 응답의 것인지 가린다.
pub fn response_hash(bytes: &[u8]) -> u64 {
    bytes.iter().fold(0xcbf29ce484222325, |h, &b| (h ^ u64::from(b)).wrapping_mul(0x100000001b3))
}

/// 보관 형식: `SEGP`, 응답 해시(u64), 한 변(u16), 개수(u32), 조각마다 코드 포인트(u32)·역할(u8)·`size²`비트(little 비트 순서). little-endian.
pub fn encode_choices(response: u64, size: usize, choices: &[SegChoice]) -> Vec<u8> {
    let mut out = Vec::new();
    out.extend_from_slice(SEG_MAGIC);
    out.extend_from_slice(&response.to_le_bytes());
    out.extend_from_slice(&(size as u16).to_le_bytes());
    out.extend_from_slice(&(choices.len() as u32).to_le_bytes());
    for c in choices {
        out.extend_from_slice(&(c.ch as u32).to_le_bytes());
        out.push(c.role as u8);
        let mut bits = vec![0u8; (size * size).div_ceil(8)];
        for (i, _) in c.piece.iter().enumerate().filter(|(_, &on)| on) {
            bits[i / 8] |= 1 << (i % 8);
        }
        out.extend_from_slice(&bits);
    }
    out
}

/// `encode_choices`의 역. 응답 해시나 한 변이 다르거나 형식이 틀리면 `None`(낡은 보관본).
pub fn decode_choices(bytes: &[u8], response: u64, size: usize) -> Option<Vec<SegChoice>> {
    let rest = bytes.strip_prefix(SEG_MAGIC.as_slice())?;
    let (hash, rest) = rest.split_at_checked(8)?;
    let (sz, rest) = rest.split_at_checked(2)?;
    let (count, mut rest) = rest.split_at_checked(4)?;
    if u64::from_le_bytes(hash.try_into().ok()?) != response || u16::from_le_bytes(sz.try_into().ok()?) as usize != size
    {
        return None;
    }
    let per = (size * size).div_ceil(8);
    let count = u32::from_le_bytes(count.try_into().ok()?) as usize;
    if rest.len() != count * (5 + per) {
        return None;
    }
    let mut out = Vec::with_capacity(count);
    for _ in 0..count {
        let (head, tail) = rest.split_at(5 + per);
        rest = tail;
        let ch = char::from_u32(u32::from_le_bytes(head[..4].try_into().ok()?))?;
        let piece = (0..size * size).map(|i| head[5 + i / 8] >> (i % 8) & 1 == 1).collect();
        out.push(SegChoice { ch, role: head[4] as usize, piece });
    }
    Some(out)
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
