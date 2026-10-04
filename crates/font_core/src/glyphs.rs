//! 확정 획 → 슬롯별 자모 컴포넌트 → 음절 composite → 검증된 TTF.
//!
//! 컴포넌트는 원래 음절 칸 안의 위치를 그대로 쓴다(오프셋 0). 빈 슬롯은 켜진 규칙의 경로(`coverage::derive`)로만
//! 채우고 보고서에 출처를 남긴다. 필요한 슬롯이 하나라도 없는 음절은 매핑하지 않고 보고서에 남긴다(JAMO_PIPELINE §6).

use std::collections::{BTreeMap, BTreeSet};

use ink_contract::{Role, Stroke};

use crate::{
    coverage::{derive, slots, supplement_requests, FinalModel, Rules, Slot, SlotPath, SupplementRequest},
    jamo::Syllable,
    outline::{side_by_side, stroke_outline, EmBox, Outline},
    ttf::{build_font, validate, version_string, FontSpec, GlyphShape, GlyphSpec, TtfError},
};

/// 1단계 기본 모델. 종성은 배치별로 구분한다.
pub const MODEL: FinalModel = FinalModel::PerLayout;

#[derive(Debug, Clone)]
pub struct Component {
    pub outline: Outline,
    /// 윤곽을 가져온 표본.
    pub sample_id: String,
}

/// 슬롯마다 윤곽을 가져올 표본과 그 표본의 획. 한 슬롯을 여러 표본이 제공하면 가장 나중에 확정된 획이 속한 표본 하나를 쓴다.
/// `strokes`는 확정 순서여야 한다(`ProjectStore::active_strokes`).
fn slot_strokes(strokes: &[Stroke], model: FinalModel) -> BTreeMap<Slot, (&str, Vec<&Stroke>)> {
    let keyed: Vec<(Slot, &Stroke)> = strokes.iter().filter_map(|s| Some((slot_of(s, model)?, s))).collect();
    let chosen: BTreeMap<Slot, &str> = keyed.iter().map(|&(slot, s)| (slot, s.sample_id.as_str())).collect();
    let mut out: BTreeMap<Slot, (&str, Vec<&Stroke>)> = BTreeMap::new();
    for (slot, s) in keyed {
        if s.sample_id == chosen[&slot] {
            out.entry(slot).or_insert_with(|| (chosen[&slot], Vec::new())).1.push(s);
        }
    }
    out
}

/// 쓴 획이 채우는 슬롯과 그 윤곽을 가져올 표본(윤곽을 만들지 않는다).
pub fn slot_samples(strokes: &[Stroke], model: FinalModel) -> BTreeMap<Slot, String> {
    slot_strokes(strokes, model).into_iter().map(|(slot, (sample, _))| (slot, sample.to_owned())).collect()
}

/// 쓴 획이 채우는 슬롯.
pub fn taken_slots(strokes: &[Stroke], model: FinalModel) -> BTreeSet<Slot> {
    slot_strokes(strokes, model).into_keys().collect()
}

/// 슬롯별 컴포넌트. `outline`이 (표본, 역할, 그 슬롯을 채운 획들)로 슬롯의 윤곽을 만든다. 빈 윤곽은 뺀다.
pub fn components_with(
    strokes: &[Stroke],
    model: FinalModel,
    outline: impl Fn(&str, Role, &[&Stroke]) -> Outline,
) -> BTreeMap<Slot, Component> {
    slot_strokes(strokes, model)
        .into_iter()
        .map(|(slot, (sample_id, ss))| {
            let outline = outline(sample_id, ss[0].role, &ss);
            (slot, Component { outline, sample_id: sample_id.to_owned() })
        })
        .filter(|(_, c)| !c.outline.is_empty())
        .collect()
}

/// 슬롯별 컴포넌트: 획의 중심선을 고정 굵기 윤곽으로 만든다(`outline::stroke_outline`).
pub fn components(strokes: &[Stroke], model: FinalModel, em: EmBox) -> BTreeMap<Slot, Component> {
    components_with(strokes, model, |_, _, ss| {
        let mut outline = Outline::default();
        for s in ss {
            outline.extend(stroke_outline(s, em));
        }
        outline
    })
}

/// 획이 채우는 슬롯. 받침 없는 음절의 종성 획처럼 음절과 맞지 않는 역할이면 `None`.
fn slot_of(s: &Stroke, model: FinalModel) -> Option<Slot> {
    let index = match s.role {
        Role::L => 0,
        Role::V => 1,
        Role::T => 2,
    };
    slots(Syllable::decompose(s.syllable)?, model).get(index).copied()
}

/// AI 음절에서 떼어 온 조각. 쓴 획이 없는 슬롯만 채운다(쓴 것이 언제나 우선).
/// 어떤 후보 조각을 쓸지는 호출 쪽이 정하고(M4), 같은 슬롯에 여러 개를 주면 앞의 것을 쓴다.
#[derive(Debug, Clone)]
pub struct AiPiece {
    pub slot: Slot,
    pub outline: Outline,
    /// 조각을 떼어 온 출처(후보 음절 등).
    pub source: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct GenerationReport {
    /// cmap에 매핑한 음절(코드 포인트 순).
    pub mapped: Vec<char>,
    /// 작성했지만 빠진 슬롯이 있어 만들지 못한 음절과 그 슬롯.
    pub written_unmapped: Vec<(char, Vec<Slot>)>,
    /// 직접 컴포넌트 출처.
    pub components: Vec<(Slot, String)>,
    /// 쓴 획이 없어 AI 조각으로 채운 슬롯과 조각의 출처.
    pub ai_slots: Vec<(Slot, String)>,
    /// 규칙으로 채운 슬롯과 그 경로(`Reuse`·`Compound`). 규칙이 꺼져 있으면 비어 있다.
    pub derived: Vec<(Slot, SlotPath)>,
    /// 전체 11,172자에 필요한 슬롯 중 아직 없는 수.
    pub missing_slot_count: usize,
    /// 빈 슬롯을 채우려면 더 쓸 표본(목록 순서). 길이가 추가 작성량이다.
    pub supplement: Vec<SupplementRequest>,
}

#[derive(Debug, thiserror::Error)]
pub enum GenerateError {
    /// 필요한 슬롯을 모두 갖춘 음절이 아직 없다. 폰트 오류가 아니라 작성이 더 필요한 상태.
    #[error("만들 수 있는 글자가 없음")]
    NothingToMap,
    #[error(transparent)]
    Ttf(#[from] TtfError),
}

pub struct Generated {
    pub ttf: Vec<u8>,
    /// 검수 화면용 역할별 폰트(`role_fonts`). 호출 쪽이 채우며 만들지 않았으면 비어 있다.
    pub role_ttfs: Vec<Vec<u8>>,
    pub report: GenerationReport,
}

/// 검수 화면용 역할별 폰트(초성·중성·종성 순). 각 폰트는 `chars` 글자의 composite에서 그 역할의 컴포넌트만 참조해, 세 폰트를
/// 같은 자리에 겹치면 `generate_with_components`가 만든 글자와 같다. 역할별로 다른 색을 줄 수 있게 한다.
/// 조합하지 못하는 글자와 그 역할이 없는 글자(받침 없는 음절의 종성)는 해당 폰트에 넣지 않는다.
pub fn role_fonts(
    components: BTreeMap<Slot, Component>,
    ai: &[AiPiece],
    rules: Rules,
    chars: &[char],
    revision: u64,
) -> Result<Vec<Vec<u8>>, GenerateError> {
    let em = EmBox::DEFAULT;
    let slot_glyphs = slot_glyphs_from(components, ai, rules);
    let role_of = |slot: &Slot| match slot {
        Slot::Initial { .. } => 0,
        Slot::Medial { .. } => 1,
        Slot::Final { .. } => 2,
    };
    (0..3)
        .map(|role| {
            let mut glyphs: Vec<GlyphSpec> = slot_glyphs
                .outlines
                .iter()
                .map(|outline| GlyphSpec {
                    ch: None,
                    advance: em.units_per_em,
                    shape: GlyphShape::Simple(outline.clone()),
                })
                .collect();
            for &ch in chars {
                let Some(refs) = Syllable::decompose(ch as u32).and_then(|s| slot_glyphs.refs(s)) else { continue };
                let part: Vec<usize> =
                    refs.into_iter().filter(|(slot, _)| role_of(slot) == role).map(|(_, g)| g).collect();
                if !part.is_empty() {
                    glyphs.push(GlyphSpec {
                        ch: Some(ch),
                        advance: em.units_per_em,
                        shape: GlyphShape::Composite(part),
                    });
                }
            }
            let family = ["Review-L", "Review-V", "Review-T"][role];
            Ok(build_font(&FontSpec { family: family.to_owned(), version: version_string(revision), em, glyphs })?)
        })
        .collect()
}

/// 확정 획으로 TTF를 만들고 검증한다. 검증을 통과한 바이트만 돌려준다. 규칙은 쓰지 않는다(`Rules::NONE`).
/// `revision`은 획을 읽은 프로젝트 리비전이며 버전 문자열에 들어간다(`ttf::version_string`).
pub fn generate(strokes: &[Stroke], family: &str, revision: u64) -> Result<Generated, GenerateError> {
    generate_with(strokes, family, revision, Rules::NONE)
}

/// 슬롯별 글리프 윤곽. 생성과 평가(`evaluate`)가 같은 글리프를 보도록 한 곳에서 만든다.
pub(crate) struct SlotGlyphs {
    pub outlines: Vec<Outline>,
    /// 글리프마다 윤곽을 가져온 표본. 합성 글리프는 재료 두 슬롯의 표본이다.
    pub sources: Vec<Vec<String>>,
    /// 슬롯 → 글리프. 재사용 슬롯은 원래 슬롯의 글리프를 그대로 가리킨다.
    pub index: BTreeMap<Slot, usize>,
    pub components: Vec<(Slot, String)>,
    pub ai_slots: Vec<(Slot, String)>,
    pub derived: BTreeMap<Slot, SlotPath>,
}

impl SlotGlyphs {
    /// 음절 composite가 참조할 (슬롯, 글리프). 필요한 슬롯이 하나라도 없으면 매핑하지 않으므로 `None`.
    pub fn refs(&self, syllable: Syllable) -> Option<Vec<(Slot, usize)>> {
        slots(syllable, MODEL).into_iter().map(|slot| Some((slot, *self.index.get(&slot)?))).collect()
    }
}

/// 직접 컴포넌트(쓴 획 → AI 조각 순)에 켜진 규칙의 경로를 더한다. 쓴 획이 있는 슬롯은 AI 조각이,
/// 직접 컴포넌트가 있는 슬롯은 규칙이 덮지 않는다.
pub(crate) fn slot_glyphs_from(mut components: BTreeMap<Slot, Component>, ai: &[AiPiece], rules: Rules) -> SlotGlyphs {
    let mut ai_pieces: BTreeMap<Slot, &AiPiece> = BTreeMap::new();
    for piece in ai.iter().filter(|p| !p.outline.is_empty() && !components.contains_key(&p.slot)) {
        ai_pieces.entry(piece.slot).or_insert(piece);
    }
    let mut direct: BTreeSet<Slot> = components.keys().copied().collect();
    direct.extend(ai_pieces.keys().copied());
    let derived = derive(&direct, MODEL, rules);
    let report_sources = components.iter().map(|(&slot, c)| (slot, c.sample_id.clone())).collect();
    let ai_slots = ai_pieces.iter().map(|(&slot, p)| (slot, p.source.clone())).collect();
    // AI 조각도 컴포넌트로 넣는다. 조각이 없으면 글리프 순서가 이전과 같다.
    for (&slot, piece) in &ai_pieces {
        components.insert(slot, Component { outline: piece.outline.clone(), sample_id: piece.source.clone() });
    }
    let mut index: BTreeMap<Slot, usize> = components.keys().enumerate().map(|(i, &slot)| (slot, i)).collect();

    // 재사용은 원래 슬롯의 글리프를 그대로 참조하고, 합성은 새 단순 글리프가 된다(composite는 단순 글리프만 참조).
    // 합성 재료가 재사용 슬롯일 수 있으므로 재사용을 먼저 넣는다.
    let (mut outlines, mut sources): (Vec<Outline>, Vec<Vec<String>>) =
        components.into_values().map(|c| (c.outline, vec![c.sample_id])).unzip();
    for (&slot, path) in &derived {
        if let SlotPath::Reuse(from) = *path {
            index.insert(slot, index[&from]);
        }
    }
    for (&slot, path) in &derived {
        if let SlotPath::Compound(front, back) = *path {
            let (front, back) = (index[&front], index[&back]);
            outlines.push(side_by_side(&outlines[front], &outlines[back]));
            sources.push([sources[front].clone(), sources[back].clone()].concat());
            index.insert(slot, outlines.len() - 1);
        }
    }
    SlotGlyphs { outlines, sources, index, components: report_sources, ai_slots, derived }
}

/// `generate`에 빈 슬롯을 채울 규칙을 더한다. 직접 표본이 있는 슬롯은 규칙이 덮지 않는다.
pub fn generate_with(
    strokes: &[Stroke],
    family: &str,
    revision: u64,
    rules: Rules,
) -> Result<Generated, GenerateError> {
    generate_with_ai(strokes, &[], family, revision, rules)
}

/// `generate_with`에 AI 조각을 더한다. 쓴 획이 있는 슬롯은 조각이 덮지 않는다.
pub fn generate_with_ai(
    strokes: &[Stroke],
    ai: &[AiPiece],
    family: &str,
    revision: u64,
    rules: Rules,
) -> Result<Generated, GenerateError> {
    generate_with_components(strokes, components(strokes, MODEL, EmBox::DEFAULT), ai, family, revision, rules)
}

/// `generate_with_ai`의 직접 컴포넌트를 호출 쪽이 정한다(`components_with`). `strokes`는 쓴 음절을 알려 주는 데만 쓴다.
pub fn generate_with_components(
    strokes: &[Stroke],
    components: BTreeMap<Slot, Component>,
    ai: &[AiPiece],
    family: &str,
    revision: u64,
    rules: Rules,
) -> Result<Generated, GenerateError> {
    let em = EmBox::DEFAULT;
    let mut slot_glyphs = slot_glyphs_from(components, ai, rules);
    let index = &slot_glyphs.index;

    let mut glyphs: Vec<GlyphSpec> = std::mem::take(&mut slot_glyphs.outlines)
        .into_iter()
        .map(|outline| GlyphSpec { ch: None, advance: em.units_per_em, shape: GlyphShape::Simple(outline) })
        .collect();
    let mut mapped = Vec::new();
    let mut missing_slots: BTreeSet<Slot> = BTreeSet::new();
    for syllable in Syllable::all() {
        missing_slots.extend(slots(syllable, MODEL).into_iter().filter(|s| !index.contains_key(s)));
        if let Some(refs) = slot_glyphs.refs(syllable) {
            mapped.push(syllable.to_char());
            glyphs.push(GlyphSpec {
                ch: Some(syllable.to_char()),
                advance: em.units_per_em,
                shape: GlyphShape::Composite(refs.into_iter().map(|(_, g)| g).collect()),
            });
        }
    }
    if mapped.is_empty() {
        return Err(GenerateError::NothingToMap);
    }

    let mut written: Vec<Syllable> = strokes.iter().filter_map(|s| Syllable::decompose(s.syllable)).collect();
    written.sort_by_key(|s| s.codepoint());
    written.dedup();
    let written_unmapped = written
        .into_iter()
        .filter_map(|s| {
            let missing: Vec<Slot> = slots(s, MODEL).into_iter().filter(|slot| !index.contains_key(slot)).collect();
            (!missing.is_empty()).then(|| (s.to_char(), missing))
        })
        .collect();
    let missing_slot_count = missing_slots.len();
    let supplement = supplement_requests(missing_slots, MODEL);

    let ttf = build_font(&FontSpec { family: family.to_owned(), version: version_string(revision), em, glyphs })?;
    if validate(&ttf)?.mapped != mapped {
        return Err(TtfError::Invalid("cmap이 조합한 음절과 다름".into()).into());
    }
    Ok(Generated {
        ttf,
        role_ttfs: Vec::new(),
        report: GenerationReport {
            mapped,
            written_unmapped,
            components: slot_glyphs.components,
            ai_slots: slot_glyphs.ai_slots,
            derived: slot_glyphs.derived.into_iter().collect(),
            missing_slot_count,
            supplement,
        },
    })
}
