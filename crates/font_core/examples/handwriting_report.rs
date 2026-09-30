//! 저장소에 실제로 쓴 획으로 손글씨 실험 보고서(`font_core::experiment`)와 규칙별 미작성 음절 평가를 출력한다.
//! 절차는 JAMO_PIPELINE 「손글씨 실험 절차」.
//!
//! `cargo run -p font_core --example handwriting_report -- <저장소 경로> <프로젝트 id>`

use std::path::Path;

use font_core::{
    coverage::Rules,
    evaluate::evaluate,
    experiment::{analyze, PairScore},
};

/// 폰트 대리 검증의 F1(experiments/composition-level/FINDINGS.md). 손글씨 값과 나란히 본다.
const FONT_INITIALS: [(&str, f64); 11] = [
    ("기준선(민)", 0.873),
    ("기준선(받침)", 0.947),
    ("ㅗ↔ㅘ(민)", 0.558),
    ("ㅗ↔ㅘ(받침)", 0.601),
    ("ㅏ↔ㅘ(민)", 0.496),
    ("ㅏ↔ㅘ(받침)", 0.560),
    ("ㅏ↔ㅗ(민)", 0.367),
    ("ㅏ↔ㅗ(받침)", 0.399),
    ("받침유무(ㅏ)", 0.628),
    ("받침유무(ㅗ)", 0.672),
    ("받침유무(ㅘ)", 0.704),
];
const FONT_COMPOUND: [(&str, f64); 3] = [("합성", 0.801), ("겹치기", 0.742), ("뒤바꿈", 0.650)];

fn table(title: &str, scores: &[PairScore], font: &[(&str, f64)]) {
    // 종류 이름이 바뀌면 폰트 열이 조용히 비지 않게 한다.
    for (kind, _) in font {
        assert!(scores.iter().any(|s| s.kind == *kind), "폰트 대리 값의 종류가 보고서에 없음: {kind}");
    }
    println!("\n{title}");
    println!("  {:<14} {:>4} {:>5} {:>6} {:>6} {:>6}", "종류", "묶음", "쌍", "F1", "IoU", "폰트F1");
    for s in scores {
        let font = font.iter().find(|(k, _)| *k == s.kind).map_or("-".to_owned(), |(_, v)| format!("{v:.3}"));
        if s.pairs == 0 {
            println!("  {:<14} {:>4} {:>5} {:>6} {:>6} {font:>6}", s.kind, 0, 0, "-", "-");
        } else {
            println!("  {:<14} {:>4} {:>5} {:>6.3} {:>6.3} {font:>6}", s.kind, s.groups, s.pairs, s.f1, s.iou);
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [root, project] = args.as_slice() else {
        eprintln!("사용법: handwriting_report <저장소 경로> <프로젝트 id>");
        std::process::exit(2);
    };
    // `ProjectStore::open`은 없는 경로를 만들므로 먼저 확인한다.
    if !Path::new(root).is_dir() {
        eprintln!("저장소 없음: {root}");
        std::process::exit(2);
    }
    let store = project_store::ProjectStore::open(root).expect("저장소 열기 실패");
    let revision = store.revision(project).unwrap_or_else(|e| {
        eprintln!("{e}");
        std::process::exit(2);
    });
    let strokes = store.active_strokes(project).expect("획 읽기 실패");
    println!("리비전 {revision}, 획 {}개 (점수는 제자리 64×64, F1은 1칸 허용)", strokes.len());

    let e = analyze(&strokes);
    table(
        "초성 칸 비교 (배치 3종 기준. 앱 초성 묶음은 6그룹이라 ㅗ↔ㅘ는 이제 다른 묶음이다)",
        &e.initials,
        &FONT_INITIALS,
    );
    table("받침 배치 간 재사용 (reuse_final)", &e.final_reuse, &[]);
    table("겹받침 합성 vs 직접 표본 (compound_final)", &e.compound, &FONT_COMPOUND);

    println!("\n규칙별 미작성 음절 평가 (자모끼리 겹친 비율)");
    println!("  {:<16} {:>6} {:>6} {:>6} {:>6} {:>6}", "규칙", "원본자", "원본평균", "재조합자", "평균", "p95");
    for (name, rules) in [
        ("없음", Rules::NONE),
        ("reuse", Rules { reuse_final: true, compound_final: false }),
        ("compound", Rules { reuse_final: false, compound_final: true }),
        ("reuse+compound", Rules { reuse_final: true, compound_final: true }),
    ] {
        let v = evaluate(&strokes, rules);
        println!(
            "  {name:<16} {:>6} {:>6.3} {:>6} {:>6.3} {:>6.3}",
            v.reproduced.count, v.reproduced.mean, v.recombined.count, v.recombined.mean, v.recombined.p95
        );
    }
}
