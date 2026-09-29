//! 쓴 36자(`coverage::AI_REFERENCES`)만으로 조합 엔진이 11,172자를 얼마나 만드는지 잰다. AI는 쓰지 않는다.
//! 규칙(`coverage::Rules`) 네 가지 설정마다 직접·규칙 슬롯 수, 만든 글자 수(전체·KS X 1001), 빠진 슬롯을 역할별로 보인다.
//! 빠진 슬롯을 덮는 데 필요한 추가 글자 수는 하한(역할별 빠진 슬롯 수의 최댓값)과 탐욕 상한으로 둘러싼다.
//!
//! `cargo run -p font_core --release --example compose_coverage -- <저장소 경로> <프로젝트 id>`

use std::{collections::BTreeSet, path::Path};

use font_core::{
    coverage::{slots, universe, Rules, Slot, SlotPath},
    glyphs::{generate_with, MODEL},
    jamo::Syllable,
};

// 앱 밖 코드라 공개 모듈이 아니다. 같은 파일을 그대로 가져와 KS X 1001 2,350자를 얻는다.
#[path = "../src/ks_x_1001.rs"]
#[allow(dead_code)]
mod ks_x_1001;

const SETTINGS: [(&str, Rules); 4] = [
    ("규칙 없음", Rules::NONE),
    ("재사용", Rules { reuse_final: true, compound_final: false }),
    ("합성", Rules { reuse_final: false, compound_final: true }),
    ("재사용+합성", Rules { reuse_final: true, compound_final: true }),
];

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [root, project] = args.as_slice() else {
        eprintln!("사용법: compose_coverage <저장소 경로> <프로젝트 id>");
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
    let written: BTreeSet<u32> = strokes.iter().map(|s| s.syllable).collect();
    println!("리비전 {revision}, 획 {}개, 쓴 음절 {}자", strokes.len(), written.len());

    let ks: Vec<Syllable> = ks_x_1001::KS_X_1001.chars().map(|c| Syllable::decompose(c as u32).unwrap()).collect();
    let all = universe(MODEL);
    let ks_slots: BTreeSet<Slot> = ks.iter().flat_map(|&s| slots(s, MODEL)).collect();
    println!("필요 슬롯 {}개(KS X 1001 밖 {}개)\n", all.len(), all.difference(&ks_slots).count());
    println!(
        "{:<12} 직접 규칙 빠짐 | 만든 글자(전체/KS) 못 만든 쓴 글자 | 빠진 초·중·종 밖KS | 추가 글자 하한~탐욕 | 요청",
        "설정"
    );

    let mut reports = Vec::new();
    for (name, rules) in SETTINGS {
        let out = generate_with(&strokes, "Coverage", revision, rules).expect("생성 실패");
        let r = &out.report;
        let have: BTreeSet<Slot> =
            r.components.iter().map(|&(s, _)| s).chain(r.derived.iter().map(|&(s, _)| s)).collect();
        let missing: BTreeSet<Slot> = all.difference(&have).copied().collect();
        assert_eq!(missing.len(), r.missing_slot_count);
        let count = |f: fn(&Slot) -> bool| missing.iter().filter(|s| f(s)).count();
        let (mi, mm, mf) = (
            count(|s| matches!(s, Slot::Initial { .. })),
            count(|s| matches!(s, Slot::Medial { .. })),
            count(|s| matches!(s, Slot::Final { .. })),
        );
        let outside = missing.difference(&ks_slots).count();
        let ks_mapped = r.mapped.iter().filter(|&&c| ks.iter().any(|s| s.to_char() == c)).count();
        let (low, high) = (mi.max(mm).max(mf), greedy_cover(&missing));
        println!(
            "{name:<12} {:>4} {:>4} {:>5} | {:>6}/{:<5} {:>10} | {mi:>3} {mm:>3} {mf:>3} {outside:>4} | {low:>3}~{high:<3} | {:>3}",
            r.components.len(),
            r.derived.len(),
            r.missing_slot_count,
            r.mapped.len(),
            ks_mapped,
            r.written_unmapped.len(),
            r.supplement.len(),
        );
        reports.push((name, out.report));
    }

    for (name, r) in &reports {
        let reuse = r.derived.iter().filter(|(_, p)| matches!(p, SlotPath::Reuse(_))).count();
        if r.derived.is_empty() {
            continue;
        }
        println!("\n[{name}] 규칙 슬롯 {}개(재사용 {reuse}, 합성 {})", r.derived.len(), r.derived.len() - reuse);
        for (slot, path) in &r.derived {
            match path {
                SlotPath::Reuse(from) => println!("  {slot} <- {from}"),
                SlotPath::Compound(a, b) => println!("  {slot} <- {a} + {b}"),
            }
        }
    }

    let (name, none) = &reports[0];
    println!("\n[{name}] 못 만든 쓴 글자: {:?}", none.written_unmapped.iter().map(|(c, _)| *c).collect::<String>());
    println!("[{name}] 직접 슬롯을 낸 글자: {}", written.iter().filter_map(|&c| char::from_u32(c)).collect::<String>());
    let last = &reports[reports.len() - 1].1;
    let need: Vec<String> =
        last.supplement.iter().map(|q| format!("{}({}슬롯)", q.syllable.to_char(), q.slots.len())).collect();
    println!("[{}] 남은 요청 {}개: {}", reports[reports.len() - 1].0, need.len(), need.join(" "));
}

/// 빠진 슬롯을 모두 덮는 음절 수의 탐욕 상한. 후보는 11,172자 전부다.
fn greedy_cover(missing: &BTreeSet<Slot>) -> usize {
    let mut left = missing.clone();
    let mut n = 0;
    while !left.is_empty() {
        let best =
            Syllable::all().max_by_key(|&s| slots(s, MODEL).iter().filter(|x| left.contains(x)).count()).unwrap();
        for s in slots(best, MODEL) {
            left.remove(&s);
        }
        n += 1;
    }
    n
}
