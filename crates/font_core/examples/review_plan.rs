//! 생성 계획(`generation_plan`)과 검수 글자(`review_plan`)가 몇 자인지 보인다. 쓴 36자는 `coverage::ai_reference_samples`.
//!
//! `cargo run -p font_core --release --example review_plan`

use font_core::coverage::{ai_reference_samples, covered, generation_plan, review_plan};
use font_core::glyphs::MODEL;

fn main() {
    let written = ai_reference_samples();
    let taken = covered(&written, MODEL);
    let t = std::time::Instant::now();
    let plan = generation_plan(&taken, &written);
    let gen_ms = t.elapsed().as_millis();
    let review = review_plan(&plan, &written);
    println!(
        "생성 {}자(짧은 슬롯 {}), 검수 {}자, 계산 {gen_ms}ms+{}ms",
        plan.syllables.len(),
        plan.short.len(),
        review.len(),
        t.elapsed().as_millis() - gen_ms
    );
    println!("{}", review.iter().map(|s| s.to_char()).collect::<String>());
}
