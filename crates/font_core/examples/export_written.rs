//! 저장소에 실제로 쓴 음절을 쓴 그대로 TTF로 내보낸다. 조합하지 않고 표본마다 그 표본의 획만 그린다.
//! AI 생성 실험(ML_PLAN)의 참고 글자와 정답 글자로 쓴다. 같은 음절을 여러 번 썼으면 마지막 표본을 쓴다.
//!
//! `cargo run -p font_core --example export_written -- <저장소 경로> <프로젝트 id> <출력 ttf>`

use std::{collections::BTreeMap, path::Path};

use font_core::{
    outline::{stroke_outline, EmBox, Outline},
    ttf::{build_font, version_string, FontSpec, GlyphShape, GlyphSpec},
};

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

    let em = EmBox::DEFAULT;
    // 음절 → 표본 → 윤곽. 표본 ID 순서가 작성 순서와 같다고 보지 않고, 같은 음절의 표본이 여럿이면 획 순서상 나중 것을 남긴다.
    let mut samples: BTreeMap<u32, (String, Outline)> = BTreeMap::new();
    for s in &strokes {
        let entry = samples.entry(s.syllable).or_insert_with(|| (s.sample_id.clone(), Outline::default()));
        if entry.0 != s.sample_id {
            *entry = (s.sample_id.clone(), Outline::default());
        }
        entry.1.extend(stroke_outline(s, em));
    }
    let glyphs: Vec<GlyphSpec> = samples
        .iter()
        .filter_map(|(&cp, (_, outline))| {
            let ch = char::from_u32(cp)?;
            (!outline.is_empty()).then(|| GlyphSpec {
                ch: Some(ch),
                advance: em.units_per_em,
                shape: GlyphShape::Simple(outline.clone()),
            })
        })
        .collect();
    let chars: String = glyphs.iter().filter_map(|g| g.ch).collect();
    let spec = FontSpec { family: "Written".into(), version: version_string(revision), em, glyphs };
    let bytes = build_font(&spec).expect("TTF 만들기 실패");
    std::fs::write(out, bytes).expect("쓰기 실패");
    println!("리비전 {revision}, 획 {}개, 음절 {}자 → {out}", strokes.len(), chars.chars().count());
    println!("{chars}");
}
