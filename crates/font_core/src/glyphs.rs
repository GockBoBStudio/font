//! 확정 획 → 슬롯별 자모 컴포넌트 → 음절 composite → 검증된 TTF.
//!
//! 컴포넌트는 원래 음절 칸 안의 위치를 그대로 쓴다(오프셋 0). 빈 슬롯을 다른 슬롯에서 빌려 채우지 않으며,
//! 필요한 슬롯이 하나라도 없는 음절은 매핑하지 않고 보고서에 남긴다(JAMO_PIPELINE §6).

use std::collections::{BTreeMap, BTreeSet};

use ink_contract::{Role, Stroke};

use crate::{
    coverage::{slots, FinalModel, Slot},
    jamo::Syllable,
    outline::{stroke_outline, EmBox, Outline},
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

/// 슬롯별 컴포넌트. 한 슬롯을 여러 표본이 제공하면 가장 나중에 확정된 획이 속한 표본 하나를 쓴다.
/// `strokes`는 확정 순서여야 한다(`ProjectStore::active_strokes`).
pub fn components(strokes: &[Stroke], model: FinalModel, em: EmBox) -> BTreeMap<Slot, Component> {
    let keyed: Vec<(Slot, &Stroke)> = strokes.iter().filter_map(|s| Some((slot_of(s, model)?, s))).collect();
    let chosen: BTreeMap<Slot, &str> = keyed.iter().map(|&(slot, s)| (slot, s.sample_id.as_str())).collect();
    let mut out: BTreeMap<Slot, Component> = BTreeMap::new();
    for (slot, s) in keyed {
        let sample_id = chosen[&slot];
        if s.sample_id == sample_id {
            let c = out
                .entry(slot)
                .or_insert_with(|| Component { outline: Outline::default(), sample_id: sample_id.to_owned() });
            c.outline.contours.extend(stroke_outline(s, em).contours);
        }
    }
    out.retain(|_, c| !c.outline.contours.is_empty());
    out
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

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct GenerationReport {
    /// cmap에 매핑한 음절(코드 포인트 순).
    pub mapped: Vec<char>,
    /// 작성했지만 빠진 슬롯이 있어 만들지 못한 음절과 그 슬롯.
    pub written_unmapped: Vec<(char, Vec<Slot>)>,
    /// 컴포넌트 출처.
    pub components: Vec<(Slot, String)>,
    /// 전체 11,172자에 필요한 슬롯 중 아직 없는 수.
    pub missing_slot_count: usize,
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
    pub report: GenerationReport,
}

/// 확정 획으로 TTF를 만들고 검증한다. 검증을 통과한 바이트만 돌려준다.
/// `revision`은 획을 읽은 프로젝트 리비전이며 버전 문자열에 들어간다(`ttf::version_string`).
pub fn generate(strokes: &[Stroke], family: &str, revision: u64) -> Result<Generated, GenerateError> {
    let em = EmBox::DEFAULT;
    let components = components(strokes, MODEL, em);
    let index: BTreeMap<Slot, usize> = components.keys().enumerate().map(|(i, &slot)| (slot, i)).collect();
    let sources = components.iter().map(|(&slot, c)| (slot, c.sample_id.clone())).collect();

    let mut glyphs: Vec<GlyphSpec> = components
        .into_values()
        .map(|c| GlyphSpec { ch: None, advance: em.units_per_em, shape: GlyphShape::Simple(c.outline) })
        .collect();
    let mut mapped = Vec::new();
    let mut missing_slots: BTreeSet<Slot> = BTreeSet::new();
    for syllable in Syllable::all() {
        let needed = slots(syllable, MODEL);
        missing_slots.extend(needed.iter().filter(|&s| !index.contains_key(s)).copied());
        let refs: Option<Vec<usize>> = needed.iter().map(|s| index.get(s).copied()).collect();
        if let Some(refs) = refs {
            mapped.push(syllable.to_char());
            glyphs.push(GlyphSpec {
                ch: Some(syllable.to_char()),
                advance: em.units_per_em,
                shape: GlyphShape::Composite(refs),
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

    let ttf = build_font(&FontSpec { family: family.to_owned(), version: version_string(revision), em, glyphs })?;
    if validate(&ttf)?.mapped != mapped {
        return Err(TtfError::Invalid("cmap이 조합한 음절과 다름".into()).into());
    }
    Ok(Generated {
        ttf,
        report: GenerationReport { mapped, written_unmapped, components: sources, missing_slot_count },
    })
}
