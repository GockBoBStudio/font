//! 미작성 음절 평가(INPUT_SAMPLES 「앱 적용 및 검증」 4).
//!
//! 컴포넌트는 쓴 자리 그대로 쓰이므로, 모든 글리프가 그 음절 자신의 표본에서 온 음절(원본 재현)은 사용자가 쓴 모양
//! 그대로이고, 나머지(재조합)는 서로 다른 표본의 자모를 모아 부딪칠 수 있다. 음절마다 컴포넌트끼리 겹친 비율을 재
//! 두 집단으로 나눠 요약한다. 원본 재현 값은 그 필체가 원래 자모를 얼마나 붙여 쓰는지의 기준선이고, 재조합이 이보다
//! 크게 높으면 원본 표본만 잘 재현하는 결과다. 작성한 음절도 슬롯을 나중 표본에 넘겨주면 재조합이 된다.
//! 통과 기준값은 실제 손글씨로 정한다.

use std::collections::{BTreeMap, BTreeSet};

use ink_contract::Stroke;

use crate::{
    coverage::{Rules, Slot},
    glyphs::{components, slot_glyphs_from, MODEL},
    jamo::Syllable,
    outline::EmBox,
    raster::{rasterize, Mask},
};

/// 작성 요구가 아닌 미리보기용 평가 단어(INPUT_SAMPLES 「앱 적용 및 검증」 4).
pub const HELD_OUT_WORDS: [&str; 8] = ["한글", "손글씨", "안녕하세요", "읽다", "앉다", "삶", "꽃", "밖"];
/// `Evaluation::worst`에 남길 재조합 음절 수.
const WORST: usize = 20;

#[derive(Debug, Clone, PartialEq)]
pub struct SyllableScore {
    pub ch: char,
    /// 작성한 음절이고 모든 글리프가 그 음절의 표본에서 왔다.
    pub reproduced: bool,
    /// 두 컴포넌트가 함께 칠한 칸 ÷ 둘 중 작은 컴포넌트의 칸의 최댓값. 0이면 부딪치지 않는다.
    pub overlap: f64,
    /// `overlap`을 만든 두 슬롯. 겹침이 없으면 `None`.
    pub pair: Option<(Slot, Slot)>,
}

#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct Summary {
    pub count: usize,
    pub mean: f64,
    pub p95: f64,
    pub max: f64,
}

impl Summary {
    fn of(scores: &[&SyllableScore]) -> Self {
        let mut v: Vec<f64> = scores.iter().map(|s| s.overlap).collect();
        if v.is_empty() {
            return Self::default();
        }
        v.sort_by(f64::total_cmp);
        let p95 = v[(v.len() * 95).div_ceil(100) - 1];
        Self { count: v.len(), mean: v.iter().sum::<f64>() / v.len() as f64, p95, max: v[v.len() - 1] }
    }
}

/// 평가 단어의 음절별 점수. 매핑되지 않은 음절은 `None`.
pub type WordScores = Vec<(char, Option<SyllableScore>)>;

#[derive(Debug, Clone, PartialEq)]
pub struct Evaluation {
    /// 매핑된 원본 재현 음절. 기준선.
    pub reproduced: Summary,
    /// 매핑된 나머지 음절.
    pub recombined: Summary,
    /// 작성했지만 다른 표본의 글리프가 섞여 재조합에 든 음절 수.
    pub written_recombined: usize,
    pub words: Vec<(&'static str, WordScores)>,
    /// 겹침이 큰 순서의 재조합 음절(최대 20개, 겹침 0 제외).
    pub worst: Vec<SyllableScore>,
}

/// 생성과 같은 규칙으로 글리프를 조립해 매핑되는 모든 음절을 평가한다.
pub fn evaluate(strokes: &[Stroke], rules: Rules) -> Evaluation {
    let em = EmBox::DEFAULT;
    let glyphs = slot_glyphs_from(components(strokes, MODEL, em), &[], rules);
    let masks: Vec<Mask> = glyphs.outlines.iter().map(|o| rasterize(&o.path, em)).collect();
    let counts: Vec<u32> = masks.iter().map(Mask::count).collect();
    let mut own: BTreeMap<u32, BTreeSet<&str>> = BTreeMap::new();
    for s in strokes {
        own.entry(s.syllable).or_default().insert(&s.sample_id);
    }

    let score = |s: Syllable| -> Option<SyllableScore> {
        let parts = glyphs.refs(s)?;
        let mut best = (0.0, None);
        for (i, &(a, ga)) in parts.iter().enumerate() {
            for &(b, gb) in &parts[i + 1..] {
                let smaller = counts[ga].min(counts[gb]);
                let ratio = if smaller == 0 { 0.0 } else { masks[ga].overlap(&masks[gb]) as f64 / smaller as f64 };
                if ratio > best.0 {
                    best = (ratio, Some((a, b)));
                }
            }
        }
        let reproduced = own
            .get(&s.codepoint())
            .is_some_and(|ids| parts.iter().all(|&(_, g)| glyphs.sources[g].iter().all(|x| ids.contains(x.as_str()))));
        Some(SyllableScore { ch: s.to_char(), reproduced, overlap: best.0, pair: best.1 })
    };

    let scores: Vec<SyllableScore> = Syllable::all().filter_map(score).collect();
    let (reproduced, recombined): (Vec<&SyllableScore>, Vec<&SyllableScore>) =
        scores.iter().partition(|s| s.reproduced);
    let written_recombined = recombined.iter().filter(|s| own.contains_key(&(s.ch as u32))).count();
    let mut worst: Vec<SyllableScore> = recombined.iter().filter(|s| s.overlap > 0.0).map(|&s| s.clone()).collect();
    worst.sort_by(|a, b| b.overlap.total_cmp(&a.overlap));
    worst.truncate(WORST);
    let words = HELD_OUT_WORDS
        .iter()
        .map(|&w| {
            let chars = w.chars().map(|c| (c, Syllable::decompose(c as u32).and_then(score))).collect();
            (w, chars)
        })
        .collect();
    Evaluation {
        reproduced: Summary::of(&reproduced),
        recombined: Summary::of(&recombined),
        written_recombined,
        words,
        worst,
    }
}
