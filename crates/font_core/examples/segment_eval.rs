//! 단계 입력으로 받은 저장소의 역할을 지우고 `font_core::segment`로 다시 맞혀 오배정률을 잰다(JAMO_PIPELINE 4절).
//! 단계 입력의 역할은 사용자가 버튼으로 정한 정답이다.
//!
//! `cargo run -p font_core --example segment_eval -- <저장소 경로> <프로젝트 id>`

use std::{collections::BTreeMap, path::Path};

use font_core::segment::{expected_strokes, role_costs, segment};
use ink_contract::{Role, Stroke, VowelLayout};

#[derive(Default)]
struct Tally {
    syllables: usize,
    wrong_syllables: usize,
    strokes: usize,
    wrong_strokes: usize,
    /// 정답 역할이 획 순서상 이어지지 않거나 역할이 빠져 순서 가정으로는 맞힐 수 없는 음절.
    unordered: usize,
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [root, project] = args.as_slice() else {
        eprintln!("사용법: segment_eval <저장소 경로> <프로젝트 id>");
        std::process::exit(2);
    };
    // `ProjectStore::open`은 없는 경로를 만들므로 먼저 확인한다.
    if !Path::new(root).is_dir() {
        eprintln!("저장소 없음: {root}");
        std::process::exit(2);
    }
    let store = project_store::ProjectStore::open(root).expect("저장소 열기 실패");
    let strokes = store.active_strokes(project).unwrap_or_else(|e| {
        eprintln!("{e}");
        std::process::exit(2);
    });
    let mut samples: BTreeMap<String, Vec<Stroke>> = BTreeMap::new();
    for s in strokes {
        samples.entry(s.sample_id.clone()).or_default().push(s);
    }

    let mut by_layout: BTreeMap<&str, Tally> = BTreeMap::new();
    let mut misses = Vec::new();
    // 2위 후보와의 비용 차이: [맞힌 음절, 틀린 음절]. 작성 화면의 확인 권고 기준을 정하는 데 쓴다.
    let mut margins: [Vec<f64>; 2] = Default::default();
    for strokes in samples.values_mut() {
        strokes.sort_by_key(|s| s.order);
        let first = &strokes[0];
        let syllable = char::from_u32(first.syllable).unwrap();
        let layout = match first.layout.vowel {
            VowelLayout::Vertical => "세로",
            VowelLayout::Horizontal => "가로",
            VowelLayout::Mixed => "섞임",
        };
        let tally = by_layout.entry(layout).or_default();
        let truth: Vec<Role> = strokes.iter().map(|s| s.role).collect();
        let expected = expected_strokes(first.syllable).unwrap();
        let ordered = truth.windows(2).all(|w| w[0] as u8 <= w[1] as u8) && {
            let mut r = truth.clone();
            r.dedup();
            r.len() == if expected[2] > 0 { 3 } else { 2 }
        };
        tally.syllables += 1;
        if !ordered {
            tally.unordered += 1;
            continue;
        }
        let Some(costs) = strokes.iter().map(role_costs).collect::<Option<Vec<_>>>() else {
            eprintln!("구역 표에 없는 음절: {syllable}");
            continue;
        };
        let got = segment(&costs, expected, &[], true).expect("순서 가정을 만족하는 음절은 후보가 있다");
        let wrong = got.roles.iter().zip(&truth).filter(|(a, b)| a != b).count();
        tally.strokes += truth.len();
        tally.wrong_strokes += wrong;
        margins[usize::from(wrong > 0)].push(got.margin);
        if wrong > 0 {
            tally.wrong_syllables += 1;
            let show = |roles: &[Role]| roles.iter().map(|r| format!("{r:?}")).collect::<String>();
            misses.push(format!("{syllable} 정답 {} 추정 {} 여백 {:.3}", show(&truth), show(&got.roles), got.margin));
            // 획마다 칸 좌표의 가로 범위와 역할 비용. 구역 경계가 필체와 어긋난 곳을 찾는다.
            for (s, c) in strokes.iter().zip(&costs) {
                let (x0, x1) = s
                    .cell_points()
                    .map(|(x, _)| x)
                    .fold((f64::INFINITY, f64::NEG_INFINITY), |(a, b), x| (a.min(x), b.max(x)));
                misses
                    .push(format!("    {:?} x {x0:.2}–{x1:.2} 비용 L {:.3} V {:.3} T {:.3}", s.role, c[0], c[1], c[2]));
            }
        }
    }

    println!("{:<6} {:>6} {:>8} {:>8} {:>6} {:>8}", "배치", "음절", "틀린음절", "획", "틀린획", "순서깨짐");
    let mut total = Tally::default();
    for (layout, t) in &by_layout {
        println!(
            "{layout:<6} {:>6} {:>8} {:>8} {:>6} {:>8}",
            t.syllables, t.wrong_syllables, t.strokes, t.wrong_strokes, t.unordered
        );
        total.syllables += t.syllables;
        total.wrong_syllables += t.wrong_syllables;
        total.strokes += t.strokes;
        total.wrong_strokes += t.wrong_strokes;
        total.unordered += t.unordered;
    }
    let judged = total.syllables - total.unordered;
    println!(
        "전체   {:>6} {:>8} {:>8} {:>6} {:>8}",
        total.syllables, total.wrong_syllables, total.strokes, total.wrong_strokes, total.unordered
    );
    if judged > 0 {
        println!(
            "음절 오배정률 {:.1}% · 획 오배정률 {:.1}% (순서 깨진 음절 제외)",
            100.0 * total.wrong_syllables as f64 / judged as f64,
            100.0 * total.wrong_strokes as f64 / total.strokes as f64
        );
    }
    for (label, m) in ["맞힌", "틀린"].iter().zip(&mut margins) {
        m.sort_by(f64::total_cmp);
        let shown: Vec<String> = m.iter().map(|x| format!("{x:.3}")).collect();
        println!("{label} 음절 여백: {}", shown.join(" "));
    }
    for m in misses {
        println!("  {m}");
    }
}
