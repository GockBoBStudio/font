//! 저장소에 실제로 쓴 획으로 미작성 음절 평가(`font_core::evaluate`)를 출력한다.
//!
//! `cargo run -p font_core --example evaluate_project -- <저장소 경로> <프로젝트 id> [reuse] [compound]`

use std::path::Path;

use font_core::{
    coverage::Rules,
    evaluate::{evaluate, Summary, SyllableScore},
};

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [root, project, flags @ ..] = args.as_slice() else {
        eprintln!("사용법: evaluate_project <저장소 경로> <프로젝트 id> [reuse] [compound]");
        std::process::exit(2);
    };
    // `ProjectStore::open`은 없는 경로를 만들므로 먼저 확인한다.
    if !Path::new(root).is_dir() {
        eprintln!("저장소 없음: {root}");
        std::process::exit(2);
    }
    let rules = Rules {
        reuse_final: flags.iter().any(|f| f == "reuse"),
        compound_final: flags.iter().any(|f| f == "compound"),
    };
    let store = project_store::ProjectStore::open(root).expect("저장소 열기 실패");
    let revision = store.revision(project).unwrap_or_else(|e| {
        eprintln!("{e}");
        std::process::exit(2);
    });
    let strokes = store.active_strokes(project).expect("획 읽기 실패");
    let e = evaluate(&strokes, rules);

    let summary = |name: &str, s: &Summary| {
        println!("{name}: {}자, 평균 {:.3}, p95 {:.3}, 최대 {:.3}", s.count, s.mean, s.p95, s.max)
    };
    let line = |s: &SyllableScore| {
        let pair = s.pair.map(|(a, b)| format!(" {a} × {b}")).unwrap_or_default();
        format!("{} {:.3}{}{pair}", s.ch, s.overlap, if s.reproduced { " (원본)" } else { "" })
    };
    println!("리비전 {revision}, 획 {}개, 규칙 {rules:?}", strokes.len());
    summary("원본 재현", &e.reproduced);
    summary("재조합", &e.recombined);
    println!("  재조합 중 작성한 음절 {}자", e.written_recombined);
    println!("\n평가 단어");
    for (word, chars) in &e.words {
        let parts: Vec<String> =
            chars.iter().map(|(c, s)| s.as_ref().map(line).unwrap_or_else(|| format!("{c} 만들 수 없음"))).collect();
        println!("  {word}: {}", parts.join(" / "));
    }
    println!("\n겹침이 큰 재조합 음절");
    for s in &e.worst {
        println!("  {}", line(s));
    }
}
