//! `fixtures/ink/layouts_6.json`으로 TTF를 만들어 파일로 쓴다. 외부 렌더러(CoreText 등) 확인용.
//!
//! `cargo run -p font_core --example gen_fixture_font -- [출력 경로]`

use std::path::PathBuf;

fn main() {
    let out = std::env::args().nth(1).map(PathBuf::from).unwrap_or_else(|| PathBuf::from("target/fixture.ttf"));
    let strokes = ink_contract::fixtures::strokes("layouts_6.json");
    let generated = font_core::glyphs::generate(&strokes, "Songeulkkol Fixture", 0).expect("생성 실패");
    std::fs::write(&out, &generated.ttf).unwrap();
    let r = &generated.report;
    println!("{} ({} bytes)", out.display(), generated.ttf.len());
    println!("매핑: {}", r.mapped.iter().collect::<String>());
    println!("컴포넌트 {}개, 빠진 슬롯 {}개", r.components.len(), r.missing_slot_count);
}
