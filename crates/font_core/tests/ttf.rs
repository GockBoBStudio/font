use font_core::ttf::smoke_font;
use write_fonts::read::{tables::glyf::Glyph, FontRef, TableProvider};

/// 스모크 폰트를 다시 파싱해 필수 테이블·매핑·윤곽을 확인한다.
/// 전체 폰트 검증기(OTS/fontspec) 연동은 1단계에서 추가한다.
#[test]
fn smoke_font_parses_back() {
    let bytes = smoke_font().unwrap();
    let font = FontRef::new(&bytes).unwrap();
    for tag in [b"head", b"hhea", b"maxp", b"OS/2", b"hmtx", b"cmap", b"loca", b"glyf", b"name", b"post"] {
        assert!(font.table_data(write_fonts::types::Tag::new(tag)).is_some(), "{}", String::from_utf8_lossy(tag));
    }
    assert_eq!(font.maxp().unwrap().num_glyphs(), 3);
    let cmap = font.cmap().unwrap();
    let gid = cmap.map_codepoint('가').expect("가 매핑 없음");
    assert_eq!(cmap.map_codepoint(' ').map(|g| g.to_u32()), Some(1));
    assert!(cmap.map_codepoint('나').is_none());

    let loca = font.loca(None).unwrap();
    let glyf = font.glyf().unwrap();
    match loca.get_glyf(gid, &glyf).unwrap() {
        Some(Glyph::Simple(g)) => assert_eq!(g.number_of_contours(), 1),
        _ => panic!("단순 글리프가 아님"),
    }
}
