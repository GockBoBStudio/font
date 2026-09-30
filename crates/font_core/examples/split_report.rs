//! DMF1 형식의 AI 생성 이미지(`ai_font::parse_images`)마다 떼기(`split`) 결과를 `음절<TAB>깔끔함(T/F)<TAB>조각 픽셀 수`로
//! 출력한다(구역을 모르거나 잉크가 없으면 `-`). `scripts/gen_split_fixtures.py --all`이 만든 파이썬 판정과 `diff`로 맞춘다.
//! 마지막 줄(표준 오류)은 시간이다.
//!
//! `cargo run -p font_core --release --example split_report -- target/split/all.dmf`

use font_core::{ai_font::parse_images, split::split};

fn main() {
    let path = std::env::args().nth(1).expect("사용법: split_report <dmf 파일>");
    let images = parse_images(&std::fs::read(&path).expect("파일 읽기")).expect("형식");
    let started = std::time::Instant::now();
    let mut lines = Vec::new();
    for (ch, pixels) in &images.glyphs {
        lines.push(match split(pixels, images.size, *ch) {
            None => format!("{ch}\t-"),
            Some(s) => format!(
                "{ch}\t{}\t{}",
                s.clean.iter().map(|&c| if c { 'T' } else { 'F' }).collect::<String>(),
                s.pieces.iter().map(|p| p.iter().filter(|&&b| b).count().to_string()).collect::<Vec<_>>().join(",")
            ),
        });
    }
    let elapsed = started.elapsed();
    println!("{}", lines.join("\n"));
    eprintln!(
        "{}자 {:.1} ms (한 장 평균 {:.3} ms)",
        lines.len(),
        elapsed.as_secs_f64() * 1e3,
        elapsed.as_secs_f64() * 1e3 / lines.len() as f64
    );
}
