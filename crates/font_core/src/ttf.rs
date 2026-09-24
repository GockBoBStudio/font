//! 정적 TTF 생성. 생성 엔진 후보(`write-fonts`)는 이 모듈 밖으로 노출하지 않는다.
//!
//! 자모 컴포넌트는 단순 글리프, 음절은 컴포넌트를 참조하는 composite glyph(깊이 1)로 만든다.

use write_fonts::{
    tables::{
        cmap::Cmap,
        glyf::{Anchor, Component, ComponentFlags, CompositeGlyph, GlyfLocaBuilder, Glyph, SimpleGlyph, Transform},
        head::Head,
        hhea::Hhea,
        hmtx::{Hmtx, LongMetric},
        maxp::Maxp,
        name::{Name, NameRecord},
        os2::Os2,
        post::Post,
    },
    types::{FWord, Fixed, GlyphId, GlyphId16, NameId, UfWord, Version16Dot16},
    FontBuilder, OffsetMarker,
};

use crate::outline::{EmBox, Outline};
use kurbo::PathEl;

#[derive(Debug, thiserror::Error)]
pub enum TtfError {
    #[error("글리프 수 초과: {0}")]
    TooManyGlyphs(usize),
    /// TrueType 필드(u16) 한도를 넘는 점·윤곽·컴포넌트 수. 획이 너무 많거나 길다.
    #[error("글리프 크기 초과: {0}")]
    TooLarge(String),
    #[error("cmap 충돌: {0}")]
    CmapConflict(String),
    #[error("윤곽 오류: {0}")]
    Outline(String),
    #[error("테이블 생성 실패: {0}")]
    Build(String),
    #[error("잘못된 컴포넌트 참조: {0}")]
    Component(String),
    #[error("검증 실패: {0}")]
    Invalid(String),
}

pub enum GlyphShape {
    Simple(Outline),
    /// `FontSpec::glyphs` 안의 단순 글리프 인덱스. 컴포넌트는 원래 음절 칸 위치를 그대로 쓰므로 오프셋이 없다.
    Composite(Vec<usize>),
}

/// 생성 엔진의 폰트 버전. 사용자 폰트는 `version_string`으로 리비전을 붙인다.
pub const BASE_VERSION: &str = "Version 0.001";

/// name 테이블의 버전 문자열. 고유 ID(name ID 3)에도 들어가 다시 만든 폰트를 OS가 구분하게 한다.
pub fn version_string(revision: u64) -> String {
    format!("{BASE_VERSION};r{revision}")
}

pub struct GlyphSpec {
    /// `None`이면 cmap에 넣지 않는다(자모 컴포넌트).
    pub ch: Option<char>,
    pub advance: u16,
    pub shape: GlyphShape,
}

pub struct FontSpec {
    pub family: String,
    pub version: String,
    pub em: EmBox,
    /// `.notdef`·공백은 자동으로 추가한다.
    pub glyphs: Vec<GlyphSpec>,
}

pub fn build_font(spec: &FontSpec) -> Result<Vec<u8>, TtfError> {
    let em = spec.em;
    let upm = em.units_per_em;
    let notdef = notdef_outline(em);

    // gid 0 = .notdef, 1 = space, 2.. = spec.glyphs
    const FIRST: usize = 2;
    let mut glyphs: Vec<(Option<char>, u16, Glyph)> =
        vec![(None, upm / 2, simple(&notdef)?), (Some(' '), upm / 3, Glyph::Empty)];
    for g in &spec.glyphs {
        let glyph = match &g.shape {
            GlyphShape::Simple(o) if o.is_empty() => Glyph::Empty,
            GlyphShape::Simple(o) => simple(o)?,
            GlyphShape::Composite(_) => Glyph::Empty, // 단순 글리프를 모두 만든 뒤 채운다.
        };
        glyphs.push((g.ch, g.advance, glyph));
    }
    let num_glyphs = u16::try_from(glyphs.len()).map_err(|_| TtfError::TooManyGlyphs(glyphs.len()))?;
    let (mut max_composite_points, mut max_composite_contours, mut max_components) = (0u16, 0u16, 0u16);
    for (i, g) in spec.glyphs.iter().enumerate() {
        let GlyphShape::Composite(refs) = &g.shape else { continue };
        let (mut points, mut contours) = (0usize, 0usize);
        let mut parts = Vec::with_capacity(refs.len());
        for &r in refs {
            let Some((_, _, Glyph::Simple(base))) = glyphs.get(r + FIRST) else {
                return Err(TtfError::Component(format!("글리프 {i} → {r}: 윤곽 있는 단순 글리프가 아님")));
            };
            points += point_count(base);
            contours += base.contours.len();
            let gid = GlyphId16::new((r + FIRST) as u16);
            parts.push((
                Component::new(gid, Anchor::Offset { x: 0, y: 0 }, Transform::default(), ComponentFlags::default()),
                base.bbox,
            ));
        }
        let composite = CompositeGlyph::try_from_iter(parts)
            .map_err(|_| TtfError::Component(format!("글리프 {i}: 컴포넌트 없음")))?;
        max_composite_points = max_composite_points.max(limit(points, || format!("글리프 {i} 점 {points}개"))?);
        max_composite_contours =
            max_composite_contours.max(limit(contours, || format!("글리프 {i} 윤곽 {contours}개"))?);
        max_components = max_components.max(limit(refs.len(), || format!("글리프 {i} 컴포넌트 {}개", refs.len()))?);
        glyphs[i + FIRST].2 = Glyph::Composite(composite);
    }

    let mut glyf_builder = GlyfLocaBuilder::new();
    let (mut x_min, mut y_min, mut x_max, mut y_max) = (i16::MAX, i16::MAX, i16::MIN, i16::MIN);
    let (mut max_points, mut max_contours) = (0u16, 0u16);
    let mut metrics = Vec::with_capacity(glyphs.len());
    for (_, advance, glyph) in &glyphs {
        glyf_builder.add_glyph(glyph).map_err(|e| TtfError::Build(e.to_string()))?;
        if let Glyph::Simple(s) = glyph {
            // 단순 글리프 한도는 `simple()`에서 이미 확인했다.
            max_contours = max_contours.max(s.contours.len() as u16);
            max_points = max_points.max(point_count(s) as u16);
        }
        let lsb = match glyph.bbox() {
            Some(b) => {
                x_min = x_min.min(b.x_min);
                y_min = y_min.min(b.y_min);
                x_max = x_max.max(b.x_max);
                y_max = y_max.max(b.y_max);
                b.x_min
            }
            None => 0,
        };
        metrics.push(LongMetric::new(*advance, lsb));
    }
    let (glyf, loca, loca_format) = glyf_builder.build();

    let cmap = Cmap::from_mappings(
        glyphs.iter().enumerate().filter_map(|(gid, (ch, _, _))| ch.map(|c| (c, GlyphId::new(gid as u32)))),
    )
    .map_err(|e| TtfError::CmapConflict(e.to_string()))?;

    let head = Head::new(
        Fixed::from_f64(1.0),
        0,
        write_fonts::tables::head::Flags::BASELINE_AT_Y_0 | write_fonts::tables::head::Flags::LSB_AT_X_0,
        upm,
        Default::default(),
        Default::default(),
        x_min,
        y_min,
        x_max,
        y_max,
        Default::default(),
        8,
        loca_format as i16,
    );
    let advance_max = glyphs.iter().map(|g| g.1).max().unwrap_or(upm);
    let hhea = Hhea::new(
        FWord::new(em.ascender),
        FWord::new(em.descender),
        FWord::new(0),
        UfWord::new(advance_max),
        FWord::new(0),
        FWord::new(0),
        FWord::new(x_max),
        1,
        0,
        0,
        num_glyphs,
    );
    let maxp = Maxp {
        num_glyphs,
        max_points: Some(max_points),
        max_contours: Some(max_contours),
        max_composite_points: Some(max_composite_points),
        max_composite_contours: Some(max_composite_contours),
        max_zones: Some(1),
        max_twilight_points: Some(0),
        max_storage: Some(0),
        max_function_defs: Some(0),
        max_instruction_defs: Some(0),
        max_stack_elements: Some(0),
        max_size_of_instructions: Some(0),
        max_component_elements: Some(max_components),
        max_component_depth: Some(u16::from(max_components > 0)),
    };
    let chars: Vec<u32> = glyphs.iter().filter_map(|g| g.0.map(u32::from)).collect();
    let os2 = Os2 {
        x_avg_char_width: (glyphs.iter().map(|g| g.1 as u32).sum::<u32>() / glyphs.len() as u32) as i16,
        us_weight_class: 400,
        us_width_class: 5,
        // Installable: 사용자 본인의 글씨이므로 임베딩 제한을 두지 않는다.
        fs_type: 0,
        // bit 56: Hangul Syllables
        ul_unicode_range_2: 1 << (56 - 32),
        ach_vend_id: write_fonts::types::Tag::new(b"NONE"),
        fs_selection: write_fonts::tables::os2::SelectionFlags::REGULAR
            | write_fonts::tables::os2::SelectionFlags::USE_TYPO_METRICS,
        us_first_char_index: chars.iter().copied().min().unwrap_or(0x20).min(0xFFFF) as u16,
        us_last_char_index: chars.iter().copied().max().unwrap_or(0x20).min(0xFFFF) as u16,
        s_typo_ascender: em.ascender,
        s_typo_descender: em.descender,
        s_typo_line_gap: 0,
        us_win_ascent: em.ascender.max(y_max).max(0) as u16,
        us_win_descent: (-em.descender).max(-y_min).max(0) as u16,
        // bit 19: Korean Wansung
        ul_code_page_range_1: Some(1 << 19),
        ul_code_page_range_2: Some(0),
        sx_height: Some(0),
        s_cap_height: Some(0),
        us_default_char: Some(0),
        us_break_char: Some(0x20),
        us_max_context: Some(0),
        ..Default::default()
    };
    let hmtx = Hmtx::new(metrics, vec![]);
    let post = Post { version: Version16Dot16::VERSION_3_0, ..Default::default() };
    let name = name_table(&spec.family, &spec.version);

    let mut builder = FontBuilder::new();
    let b = &mut builder;
    let err = |e: write_fonts::BuilderError| TtfError::Build(e.to_string());
    b.add_table(&head).map_err(err)?;
    b.add_table(&hhea).map_err(err)?;
    b.add_table(&maxp).map_err(err)?;
    b.add_table(&os2).map_err(err)?;
    b.add_table(&hmtx).map_err(err)?;
    b.add_table(&cmap).map_err(err)?;
    b.add_table(&loca).map_err(err)?;
    b.add_table(&glyf).map_err(err)?;
    b.add_table(&name).map_err(err)?;
    b.add_table(&post).map_err(err)?;
    Ok(builder.build())
}

/// 게시 전 검증 결과.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Validation {
    /// 공백 문자를 뺀 cmap 매핑(코드 포인트 순).
    pub mapped: Vec<char>,
    pub composites: usize,
    /// name ID 5(버전 문자열).
    pub version: String,
}

const REQUIRED_TABLES: [&[u8; 4]; 10] =
    [b"head", b"hhea", b"maxp", b"OS/2", b"hmtx", b"cmap", b"loca", b"glyf", b"name", b"post"];

fn invalid(e: impl std::fmt::Display) -> TtfError {
    TtfError::Invalid(e.to_string())
}

/// `build_font`가 만든 TTF를 다시 파싱해 그 규칙대로 만들어졌는지 확인한다: 필수 테이블,
/// 공백이 아닌 매핑 글자의 윤곽 존재, composite 참조가 단순 글리프(깊이 1), 윤곽 범위.
/// 규격 전체를 보는 검증기(OTS/fontspec) 연동은 5단계에서 한다.
pub fn validate(bytes: &[u8]) -> Result<Validation, TtfError> {
    use write_fonts::read::{tables::glyf::Glyph as Read, FontRef, TableProvider};
    let font = FontRef::new(bytes).map_err(invalid)?;
    for tag in REQUIRED_TABLES {
        if font.table_data(write_fonts::types::Tag::new(tag)).is_none() {
            return Err(invalid(format!("{} 테이블 없음", String::from_utf8_lossy(tag))));
        }
    }
    let upm = i32::from(font.head().map_err(invalid)?.units_per_em());
    let num_glyphs = font.maxp().map_err(invalid)?.num_glyphs() as usize;
    let loca = font.loca(None).map_err(invalid)?;
    let glyf = font.glyf().map_err(invalid)?;
    let cmap = font.cmap().map_err(invalid)?;
    let (_, _, subtable) = cmap.best_subtable().ok_or_else(|| invalid("cmap 하위 테이블 없음"))?;
    let name = font.name().map_err(invalid)?;
    let version = name
        .name_record()
        .iter()
        .find(|r| r.name_id() == NameId::VERSION_STRING)
        .and_then(|r| r.string(name.string_data()).ok())
        .map(|s| s.to_string())
        .ok_or_else(|| invalid("버전 문자열 없음"))?;

    // 획이 칸 밖으로 조금 나가는 것은 허용하고, 좌표 변환 오류처럼 크게 벗어난 것만 거른다.
    let in_range = |b: [i16; 4]| b.iter().all(|&v| (-upm..=2 * upm).contains(&i32::from(v)));
    // 컴포넌트는 여러 음절이 공유하므로 한 번만 확인한다.
    let mut simple_checked = vec![false; num_glyphs];
    let mut out = Validation { mapped: Vec::new(), composites: 0, version };
    for (cp, gid) in subtable.iter() {
        let Some(ch) = char::from_u32(cp) else { continue };
        // gid 0 매핑은 규격상 "매핑 없음"이다(format 4 종료 구간 등).
        if ch.is_whitespace() || gid.to_u32() == 0 {
            continue;
        }
        let glyph = |gid| loca.get_glyf(gid, &glyf).map_err(|e| invalid(format!("U+{cp:04X}: {e}")));
        let bbox = match glyph(gid)? {
            None => return Err(invalid(format!("U+{cp:04X}: 빈 윤곽"))),
            Some(Read::Simple(g)) => [g.x_min(), g.y_min(), g.x_max(), g.y_max()],
            Some(Read::Composite(g)) => {
                for c in g.components() {
                    let target = GlyphId::from(c.glyph);
                    let index = target.to_u32() as usize;
                    if simple_checked.get(index) == Some(&true) {
                        continue;
                    }
                    if index >= num_glyphs || !matches!(glyph(target)?, Some(Read::Simple(_))) {
                        return Err(invalid(format!("U+{cp:04X}: 컴포넌트 {index}가 단순 글리프가 아님")));
                    }
                    simple_checked[index] = true;
                }
                out.composites += 1;
                [g.x_min(), g.y_min(), g.x_max(), g.y_max()]
            }
        };
        if !in_range(bbox) {
            return Err(invalid(format!("U+{cp:04X}: 윤곽 범위 초과 {bbox:?}")));
        }
        out.mapped.push(ch);
    }
    Ok(out)
}

/// FFI 관통 확인용: U+AC00(가)에 사각형 하나를 매핑한 폰트.
pub fn smoke_font() -> Result<Vec<u8>, TtfError> {
    let em = EmBox::DEFAULT;
    let square = Outline::polygon(&[vec![(100.0, -20.0), (100.0, 780.0), (900.0, 780.0), (900.0, -20.0)]]);
    build_font(&FontSpec {
        family: "Songeulkkol Smoke".into(),
        version: BASE_VERSION.into(),
        em,
        glyphs: vec![GlyphSpec { ch: Some('가'), advance: em.units_per_em, shape: GlyphShape::Simple(square) }],
    })
}

fn point_count(g: &SimpleGlyph) -> usize {
    g.contours.iter().map(|c| c.len()).sum()
}

/// maxp·glyf의 u16 필드에 들어가는지 확인한다.
fn limit(n: usize, what: impl FnOnce() -> String) -> Result<u16, TtfError> {
    u16::try_from(n).map_err(|_| TtfError::TooLarge(what()))
}

fn simple(outline: &Outline) -> Result<Glyph, TtfError> {
    let path: kurbo::BezPath = outline
        .path
        .elements()
        .iter()
        .map(|&el| match el {
            PathEl::MoveTo(p) => PathEl::MoveTo(p.round()),
            PathEl::LineTo(p) => PathEl::LineTo(p.round()),
            PathEl::QuadTo(p1, p2) => PathEl::QuadTo(p1.round(), p2.round()),
            PathEl::CurveTo(p1, p2, p3) => PathEl::CurveTo(p1.round(), p2.round(), p3.round()),
            PathEl::ClosePath => PathEl::ClosePath,
        })
        .collect();
    let glyph = SimpleGlyph::from_bezpath(&path).map_err(|e| TtfError::Outline(format!("{e:?}")))?;
    limit(point_count(&glyph), || format!("단순 글리프 점 {}개", point_count(&glyph)))?;
    limit(glyph.contours.len(), || format!("단순 글리프 윤곽 {}개", glyph.contours.len()))?;
    Ok(Glyph::Simple(glyph))
}

fn notdef_outline(em: EmBox) -> Outline {
    let (w, top) = (em.units_per_em as f64 / 2.0, em.ascender as f64 * 0.8);
    let (m, inner) = (50.0, 100.0);
    Outline::polygon(&[
        // 바깥(시계) + 안쪽(반시계) = 빈 사각형
        vec![(m, 0.0), (m, top), (w - m, top), (w - m, 0.0)],
        vec![(inner, m), (w - inner, m), (w - inner, top - m), (inner, top - m)],
    ])
}

/// PostScript 이름은 ASCII 영숫자만 허용된다. 한글처럼 버려지는 글자가 있으면 원래 이름의 해시를 붙여
/// 설치 시 서로 다른 폰트가 같은 이름으로 충돌하지 않게 한다(예: "손글씨 A"와 "내 글씨 A").
fn postscript_family(family: &str) -> String {
    let ascii: String = family.chars().filter(|c| c.is_ascii_alphanumeric()).collect();
    if family.is_ascii() && !ascii.is_empty() {
        return ascii;
    }
    // FNV-1a: 빌드·플랫폼과 무관하게 같은 이름이면 같은 값.
    let hash = family.bytes().fold(0xcbf2_9ce4_8422_2325u64, |h, b| (h ^ u64::from(b)).wrapping_mul(0x100_0000_01b3));
    let prefix = if ascii.is_empty() { "Font" } else { &ascii };
    format!("{prefix}{:08X}", hash as u32)
}

fn name_table(family: &str, version: &str) -> Name {
    let ps_name = postscript_family(family) + "-Regular";
    let full = format!("{family} Regular");
    let entries = [
        (NameId::FAMILY_NAME, family.to_string()),
        (NameId::SUBFAMILY_NAME, "Regular".to_string()),
        (NameId::UNIQUE_ID, format!("{version};{ps_name}")),
        (NameId::FULL_NAME, full),
        (NameId::VERSION_STRING, version.to_string()),
        (NameId::POSTSCRIPT_NAME, ps_name),
    ];
    // Windows Unicode BMP, en-US. 레코드는 (platform, encoding, language, name id) 순 정렬이어야 한다.
    let records = entries.into_iter().map(|(id, s)| NameRecord::new(3, 1, 0x409, id, OffsetMarker::new(s))).collect();
    Name::new(records)
}
