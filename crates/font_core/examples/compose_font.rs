//! 저장소의 획으로 조합 폰트(`glyphs::generate`, 규칙 없음)를 만든다. 앱의 「만들기」와 같은 경로다.
//! 음절 글리프는 슬롯 글리프(초·중·종성 순)를 참조하는 composite이라 `ml/handwriting/slot_recompose.py`가 슬롯 윤곽을 꺼내 쓴다.
//!
//! `cargo run -p font_core --example compose_font -- <저장소 경로> <프로젝트 id> <출력 ttf>`

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [root, project, out] = args.as_slice() else {
        eprintln!("사용법: compose_font <저장소 경로> <프로젝트 id> <출력 ttf>");
        std::process::exit(2);
    };
    let store = project_store::ProjectStore::open(root).expect("저장소 열기 실패");
    let revision = store.revision(project).expect("리비전");
    let strokes = store.active_strokes(project).expect("획 읽기 실패");
    let generated = font_core::glyphs::generate(&strokes, "Composed", revision).expect("생성 실패");
    std::fs::write(out, &generated.ttf).expect("쓰기 실패");
    println!("음절 {}자, 슬롯 {}개 → {out}", generated.report.mapped.len(), generated.report.components.len());
}
