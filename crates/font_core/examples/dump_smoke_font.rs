//! 스모크 TTF를 파일로 저장한다. 외부 검증기·CoreText 확인용.
//!   cargo run -p font_core --example dump_smoke_font -- out.ttf
fn main() {
    let path = std::env::args().nth(1).unwrap_or_else(|| "smoke.ttf".into());
    std::fs::write(&path, font_core::ttf::smoke_font().unwrap()).unwrap();
    println!("{path}");
}
