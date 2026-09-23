use font_core::ttf::{smoke_font, validate};
use write_fonts::read::{tables::glyf::Glyph, FontRef, TableProvider};

/// 스모크 폰트를 다시 파싱해 필수 테이블·매핑·윤곽을 확인한다.
#[test]
fn smoke_font_parses_back() {
    let bytes = smoke_font().unwrap();
    assert_eq!(validate(&bytes).unwrap().mapped, ['가']);
    let font = FontRef::new(&bytes).unwrap();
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
