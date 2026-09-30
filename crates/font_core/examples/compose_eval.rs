//! 조합 폰트(쓴 36자 + AI 조각)와 정답(실험 54자를 쓴 그대로 그린 폰트)을 같은 폴더에 만든다. 글자별 점수·눈 비교는
//! `ml/handwriting/compose_eval.py`가 이 폰트들로 한다.
//!
//! `cargo run -p font_core --release --example compose_eval -- <AI 응답 dmf> <36자 저장소> <프로젝트> <실험 저장소> <프로젝트> <출력 폴더>`

use font_core::{
    ai_font::{ai_pieces, parse_images, written_font},
    coverage::Rules,
    glyphs::generate_with_ai,
};

fn strokes(root: &str, project: &str) -> (u64, Vec<ink_contract::Stroke>) {
    let store = project_store::ProjectStore::open(root).expect("저장소 열기 실패");
    (store.revision(project).expect("리비전"), store.active_strokes(project).expect("획 읽기 실패"))
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [dmf, mine_root, mine, truth_root, truth, out] = args.as_slice() else {
        eprintln!("사용법: compose_eval <dmf> <36자 저장소> <프로젝트> <실험 저장소> <프로젝트> <출력 폴더>");
        std::process::exit(2);
    };
    std::fs::create_dir_all(out).expect("출력 폴더");
    let images = parse_images(&std::fs::read(dmf).expect("응답 읽기")).expect("응답 형식");
    let (rev, written) = strokes(mine_root, mine);
    let pieces = ai_pieces(&images, &written);
    let composed = generate_with_ai(&written, &pieces, "Composed", rev, Rules::NONE).expect("조합 실패");
    let plain = generate_with_ai(&written, &[], "Written36", rev, Rules::NONE).expect("쓴 것만 조합 실패");
    std::fs::write(format!("{out}/composed.ttf"), &composed.ttf).expect("쓰기");
    std::fs::write(format!("{out}/written36_composed.ttf"), &plain.ttf).expect("쓰기");
    let (trev, truth_strokes) = strokes(truth_root, truth);
    std::fs::write(format!("{out}/truth.ttf"), written_font(&truth_strokes, "Truth", trev).expect("정답"))
        .expect("쓰기");
    let names = |v: &[char]| v.iter().collect::<String>();
    std::fs::write(format!("{out}/composed_mapped.txt"), names(&composed.report.mapped)).expect("쓰기");
    std::fs::write(format!("{out}/written36_mapped.txt"), names(&plain.report.mapped)).expect("쓰기");
    let ai: Vec<String> = composed.report.ai_slots.iter().map(|(s, src)| format!("{s:?}\t{src}")).collect();
    std::fs::write(format!("{out}/ai_slots.tsv"), ai.join("\n")).expect("쓰기");
    println!(
        "쓴 획 {}개, AI 조각 {}자리, 조합 {}자(쓴 것만 {}자), 정답 {}획",
        written.len(),
        composed.report.ai_slots.len(),
        composed.report.mapped.len(),
        plain.report.mapped.len(),
        truth_strokes.len()
    );
}
