//! 쓴 36자로 직접 채워지지 않는 슬롯(6그룹 기준 272개)을 AI 음절 후보로 덮는 데 음절이 몇 개, 시간이 얼마나 드는지 잰다.
//! 후보 풀 두 가지를 비교한다: KS X 1001을 먼저 쓰고 KS 밖 슬롯만 11,172자에서 고르는 방식(옛 방식, 기본)과 처음부터 11,172자.
//! 구역을 못 구한 음절(`split::role_layout`이 `None`)은 풀에서 뺀다.
//!
//! 인자로 DMF1 생성 이미지(`scripts/gen_split_fixtures.py --all`이 만드는 `target/split/all.dmf`)를 주면 `split`을 돌려
//! 역할별 깔끔한 비율 p를 재고, 후보 k개 중 하나라도 깔끔할 확률 1-(1-p)^k가 95%·99%가 되는 k를 보인다.
//!
//! `cargo run -p font_core --release --example candidate_plan [-- target/split/all.dmf]`

use std::collections::{BTreeMap, BTreeSet};

use font_core::{
    ai_font::parse_images,
    coverage::{ai_reference_samples, candidate_plan, covered, universe, CandidatePlan, Slot},
    glyphs::MODEL,
    jamo::Syllable,
    split::{role_layout, split},
};

// 앱 밖 코드라 공개 모듈이 아니다. 같은 파일을 그대로 가져와 KS X 1001 2,350자를 얻는다.
#[path = "../src/ks_x_1001.rs"]
#[allow(dead_code)]
mod ks_x_1001;

const PER_SLOT: [usize; 5] = [1, 3, 5, 10, 30];
/// ML_PLAN 「기기 안 생성」 표(Galaxy S25 Edge): 디코더 GPU fp16 약 21초 / 2,350자.
const DECODER_MS: f64 = 21_000.0 / 2350.0;
/// 같은 표: 입력 0.1~0.4초 + 인코더 5~11초.
const FIXED_SECS: (f64, f64) = (5.1, 11.4);

fn role(s: &Slot) -> usize {
    match s {
        Slot::Initial { .. } => 0,
        Slot::Medial { .. } => 1,
        Slot::Final { .. } => 2,
    }
}

fn by_role(slots: impl Iterator<Item = Slot>) -> [usize; 3] {
    let mut n = [0; 3];
    for s in slots {
        n[role(&s)] += 1;
    }
    n
}

fn main() {
    let direct = covered(&ai_reference_samples(), MODEL);
    let missing: BTreeSet<Slot> = universe(MODEL).difference(&direct).copied().collect();
    let [mi, mm, mf] = by_role(missing.iter().copied());
    println!(
        "전체 {}슬롯 중 쓴 36자로 직접 {}개, 빠진 슬롯 {}개(초성 {mi}·중성 {mm}·종성 {mf})",
        universe(MODEL).len(),
        direct.len(),
        missing.len()
    );
    assert_eq!((missing.len(), mi, mm, mf), (272, 199, 21, 52), "기준선이 compose_coverage(6그룹)와 다르다");

    let usable = |s: &Syllable| role_layout(s.to_char()).is_some();
    let all: Vec<Syllable> = Syllable::all().filter(usable).collect();
    let ks: Vec<Syllable> =
        ks_x_1001::KS_X_1001.chars().map(|c| Syllable::decompose(c as u32).unwrap()).filter(usable).collect();
    let ks_set: BTreeSet<u32> = ks.iter().map(|s| s.codepoint()).collect();
    let ks_slots: BTreeSet<Slot> = ks.iter().flat_map(|&s| font_core::coverage::slots(s, MODEL)).collect();
    println!(
        "후보 풀: 구역 있는 음절 {}자(전체 11,172자에서 {}자 제외), 그중 KS X 1001 {}자. 빠진 슬롯 중 KS 안 음절이 못 덮는 슬롯 {}개\n",
        all.len(),
        11_172 - all.len(),
        ks.len(),
        missing.difference(&ks_slots).count()
    );

    println!("후보/슬롯 | 풀          | 만들 음절 (KS 안/밖) | 2,350자 대비 | 추정 시간(초) | 후보 모자란 슬롯");
    for &k in &PER_SLOT {
        for (name, pools) in [("KS 먼저", vec![ks.clone(), all.clone()]), ("11,172자", vec![all.clone()])] {
            let plan: CandidatePlan = candidate_plan(&missing, k, &pools, MODEL);
            let n = plan.syllables.len();
            let inside = plan.syllables.iter().filter(|s| ks_set.contains(&s.codepoint())).count();
            let secs = |fixed: f64| fixed + n as f64 * (DECODER_MS + 0.1) / 1000.0;
            let short = by_role(plan.short.iter().copied());
            println!(
                "{k:>9} | {name:<10} | {n:>5} ({inside}/{}) | {:>11.1}% | {:.1}~{:.1} | {} (초{}·중{}·종{})",
                n - inside,
                100.0 * n as f64 / 2350.0,
                secs(FIXED_SECS.0),
                secs(FIXED_SECS.1),
                plan.short.len(),
                short[0],
                short[1],
                short[2]
            );
        }
    }
    println!("\n시간 = 고정(입력+인코더 {}~{}초) + 음절 수 × (디코더 {DECODER_MS:.1}ms + 떼기 0.1ms). 조합·TTF 시간은 재지 않았다.", FIXED_SECS.0, FIXED_SECS.1);

    if let Some(path) = std::env::args().nth(1) {
        clean_rates(&path);
    }
}

/// 생성 이미지에 `split`을 돌려 역할별·(초성은 묶음별) 깔끔한 비율을 낸다.
fn clean_rates(path: &str) {
    let images = parse_images(&std::fs::read(path).expect("파일 읽기")).expect("형식");
    // 키: 역할 이름, 값: (깔끔한 수, 전체)
    let mut stat: BTreeMap<String, (usize, usize)> = BTreeMap::new();
    for (ch, pixels) in &images.glyphs {
        let Some(res) = split(pixels, images.size, *ch) else { continue };
        let s = Syllable::decompose(*ch as u32).unwrap();
        let slots = font_core::coverage::slots(s, MODEL);
        for (slot, &clean) in slots.iter().zip(&res.clean) {
            let key = match slot {
                Slot::Initial { group, .. } => {
                    format!("초성 {}", font_core::jamo::INITIAL_VOWEL_GROUP_NAMES[group.vowel_group as usize])
                }
                Slot::Medial { .. } => "중성".to_string(),
                Slot::Final { .. } => "종성".to_string(),
            };
            let e = stat.entry(key).or_default();
            e.0 += usize::from(clean);
            e.1 += 1;
        }
    }
    println!(
        "\n생성 이미지 {}장의 깔끔한 비율 p와 후보 k개 중 하나라도 깔끔할 확률이 95%·99%가 되는 k(독립 가정):",
        images.glyphs.len()
    );
    println!("{:<14} {:>6} {:>7} {:>6} {:>6}", "역할", "장수", "p", "k95", "k99");
    let k = |p: f64, t: f64| {
        if p >= 1.0 {
            1.0
        } else if p <= 0.0 {
            f64::INFINITY
        } else {
            ((1.0 - t).ln() / (1.0 - p).ln()).ceil()
        }
    };
    for (name, (ok, n)) in &stat {
        let p = *ok as f64 / *n as f64;
        println!("{name:<14} {n:>6} {p:>7.3} {:>6} {:>6}", k(p, 0.95), k(p, 0.99));
    }
    println!("주의: 이미지가 옛 4그룹 시절 후보라 슬롯 분포가 다르고, `split`은 한 역할에 덩어리가 없으면 모든 역할을 깔끔하지 않음으로 표시해 역할별 p가 다른 역할 실패에 끌려 내려간다.");
}
