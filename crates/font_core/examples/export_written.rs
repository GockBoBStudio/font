//! 저장소에 실제로 쓴 음절을 쓴 그대로 TTF로 내보낸다(`ai_font::written_font`). 조합하지 않고 표본마다 그 표본의 획만 그린다.
//! AI 생성 실험(ML_PLAN)의 참고 글자와 정답 글자로 쓴다. 같은 음절을 여러 번 썼으면 마지막 표본을 쓴다.
//!
//! `cargo run -p font_core --example export_written -- <저장소 경로> <프로젝트 id> <출력 ttf>`

use std::path::Path;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [root, project, out] = args.as_slice() else {
        eprintln!("사용법: export_written <저장소 경로> <프로젝트 id> <출력 ttf>");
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
    let bytes = font_core::ai_font::written_font(&strokes, "Written", revision).expect("TTF 만들기 실패");
    std::fs::write(out, bytes).expect("쓰기 실패");
    let chars: String =
        font_core::ai_font::written_outlines(&strokes, font_core::outline::EmBox::DEFAULT).into_keys().collect();
    println!("리비전 {revision}, 획 {}개, 음절 {}자 → {out}", strokes.len(), chars.chars().count());
    println!("{chars}");
}
