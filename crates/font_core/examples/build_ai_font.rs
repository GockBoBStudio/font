//! AI 생성 서버 응답(글자 이미지 묶음)으로 폰트를 만든다. 앱의 `StoreHandle::build_ai_font`와 같은 경로를 Mac에서 확인한다.
//!
//! `cargo run -p font_core --example build_ai_font -- <응답 파일> <출력 ttf>`

use std::time::Instant;

use font_core::ai_font::{build, parse_images};

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [blob, out] = args.as_slice() else {
        eprintln!("사용법: build_ai_font <응답 파일> <출력 ttf>");
        std::process::exit(2);
    };
    let started = Instant::now();
    let images = parse_images(&std::fs::read(blob).expect("응답 읽기")).expect("응답 형식");
    let font = build(&images, "AI", 0).expect("폰트 만들기 실패");
    std::fs::write(out, &font.ttf).expect("쓰기 실패");
    println!(
        "이미지 {}장 → 글자 {}자, {} KB, {:.2}초, 변환 {:?} → {out}",
        images.glyphs.len(),
        font.mapped.len(),
        font.ttf.len() / 1024,
        started.elapsed().as_secs_f64(),
        images.placement,
    );
}
