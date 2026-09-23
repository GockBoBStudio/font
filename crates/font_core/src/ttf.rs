//! 정적 TTF 생성. 생성 엔진 후보(`write-fonts`)는 이 모듈 밖으로 노출하지 않는다.
//!
//! 현재는 단순 글리프만 만든다. 자모 글리프를 참조하는 composite glyph 조합은 1단계에서 추가한다.

use write_fonts::{
    tables::{
        cmap::Cmap,
        glyf::{GlyfLocaBuilder, Glyph, SimpleGlyph},
        head::Head,
        hhea::Hhea,
        hmtx::{Hmtx, LongMetric},
        maxp::Maxp,
        name::{Name, NameRecord},
        os2::Os2,
        post::Post,
    },
    types::{FWord, Fixed, GlyphId, NameId, UfWord, Version16Dot16},
    FontBuilder, OffsetMarker,
};

use crate::outline::{EmBox, Outline};

#[derive(Debug, thiserror::Error)]
pub enum TtfError {
    #[error("글리프 수 초과: {0}")]
    TooManyGlyphs(usize),
    #[error("cmap 충돌: {0}")]
    CmapConflict(String),
    #[error("윤곽 오류: {0}")]
    Outline(String),
    #[error("테이블 생성 실패: {0}")]
    Build(String),
}

pub struct GlyphSpec {
    pub ch: char,
    pub advance: u16,
    pub outline: Outline,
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
    let mut glyphs: Vec<(Option<char>, u16, Glyph)> =
        vec![(None, upm / 2, simple(&notdef)?), (Some(' '), upm / 3, Glyph::Empty)];
    for g in &spec.glyphs {
        let glyph = if g.outline.contours.is_empty() { Glyph::Empty } else { simple(&g.outline)? };
        glyphs.push((Some(g.ch), g.advance, glyph));
    }
    let num_glyphs = u16::try_from(glyphs.len()).map_err(|_| TtfError::TooManyGlyphs(glyphs.len()))?;

    let mut glyf_builder = GlyfLocaBuilder::new();
    let (mut x_min, mut y_min, mut x_max, mut y_max) = (i16::MAX, i16::MAX, i16::MIN, i16::MIN);
    let (mut max_points, mut max_contours) = (0u16, 0u16);
    let mut metrics = Vec::with_capacity(glyphs.len());
    for (_, advance, glyph) in &glyphs {
        glyf_builder.add_glyph(glyph).map_err(|e| TtfError::Build(e.to_string()))?;
        let lsb = match glyph {
            Glyph::Simple(s) => {
                x_min = x_min.min(s.bbox.x_min);
                y_min = y_min.min(s.bbox.y_min);
                x_max = x_max.max(s.bbox.x_max);
                y_max = y_max.max(s.bbox.y_max);
                max_contours = max_contours.max(s.contours.len() as u16);
                max_points = max_points.max(s.contours.iter().map(|c| c.len() as u16).sum::<u16>());
                s.bbox.x_min
            }
            _ => 0,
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
        max_composite_points: Some(0),
        max_composite_contours: Some(0),
        max_zones: Some(1),
        max_twilight_points: Some(0),
        max_storage: Some(0),
        max_function_defs: Some(0),
        max_instruction_defs: Some(0),
        max_stack_elements: Some(0),
        max_size_of_instructions: Some(0),
        max_component_elements: Some(0),
        max_component_depth: Some(0),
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

/// FFI 관통 확인용: U+AC00(가)에 사각형 하나를 매핑한 폰트.
pub fn smoke_font() -> Result<Vec<u8>, TtfError> {
    let em = EmBox::DEFAULT;
    let square = Outline { contours: vec![vec![(100.0, -20.0), (100.0, 780.0), (900.0, 780.0), (900.0, -20.0)]] };
    build_font(&FontSpec {
        family: "Songeulkkol Smoke".into(),
        version: "Version 0.001".into(),
        em,
        glyphs: vec![GlyphSpec { ch: '가', advance: em.units_per_em, outline: square }],
    })
}

fn simple(outline: &Outline) -> Result<Glyph, TtfError> {
    let mut path = kurbo::BezPath::new();
    for contour in &outline.contours {
        let mut it = contour.iter().map(|&(x, y)| (x.round(), y.round()));
        let Some(first) = it.next() else { continue };
        path.move_to(first);
        for p in it {
            path.line_to(p);
        }
        path.close_path();
    }
    SimpleGlyph::from_bezpath(&path).map(Glyph::Simple).map_err(|e| TtfError::Outline(format!("{e:?}")))
}

fn notdef_outline(em: EmBox) -> Outline {
    let (w, top) = (em.units_per_em as f64 / 2.0, em.ascender as f64 * 0.8);
    let (m, inner) = (50.0, 100.0);
    Outline {
        contours: vec![
            // 바깥(시계) + 안쪽(반시계) = 빈 사각형
            vec![(m, 0.0), (m, top), (w - m, top), (w - m, 0.0)],
            vec![(inner, m), (w - inner, m), (w - inner, top - m), (inner, top - m)],
        ],
    }
}

fn name_table(family: &str, version: &str) -> Name {
    let ps_name: String = family.chars().filter(|c| c.is_ascii_alphanumeric()).collect::<String>() + "-Regular";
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
