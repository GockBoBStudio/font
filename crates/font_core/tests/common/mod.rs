//! 테스트 공용: 표본 목록 A–G의 역할마다 합성 획을 넣는다.
// 테스트 파일마다 따로 컴파일되어 쓰지 않는 도우미가 생긴다.
#![allow(dead_code)]

use font_core::{coverage::sample_groups, jamo::Syllable};
use ink_contract::{InkSample, Role, Stroke, VowelLayout};

pub const A_TO_D: [char; 4] = ['A', 'B', 'C', 'D'];
pub const A_TO_G: [char; 7] = ['A', 'B', 'C', 'D', 'E', 'F', 'G'];

/// 그룹의 첫 표본.
pub fn first_of(group: char) -> Syllable {
    sample_groups().into_iter().find(|g| g.id == group).unwrap().syllables[0]
}

/// `groups`의 표본마다 역할별 획. `shape`가 (음절, 역할, fixture 획)마다 획들의 샘플을 주고, 나머지 필드는 fixture 획을 따른다.
pub fn sample_strokes(groups: &[char], shape: impl Fn(Syllable, Role, &Stroke) -> Vec<Vec<InkSample>>) -> Vec<Stroke> {
    syllable_strokes(sample_groups().into_iter().filter(|g| groups.contains(&g.id)).flat_map(|g| g.syllables), shape)
}

/// `sample_strokes`를 목록 대신 음절로 준다.
pub fn syllable_strokes(
    syllables: impl IntoIterator<Item = Syllable>,
    shape: impl Fn(Syllable, Role, &Stroke) -> Vec<Vec<InkSample>>,
) -> Vec<Stroke> {
    let template = ink_contract::fixtures::strokes("layouts_6.json").remove(0);
    let mut out = Vec::new();
    for s in syllables {
        let roles: &[Role] = if s.has_final() { &[Role::L, Role::V, Role::T] } else { &[Role::L, Role::V] };
        let sample_id = format!("sample-{:04X}", s.codepoint());
        let per_role = roles.iter().flat_map(|&role| shape(s, role, &template).into_iter().map(move |x| (role, x)));
        for (order, (role, samples)) in per_role.enumerate() {
            out.push(Stroke {
                stroke_id: format!("{sample_id}-{order}"),
                sample_id: sample_id.clone(),
                role,
                syllable: s.codepoint(),
                layout: s.layout(),
                order: order as u32,
                samples,
                ..template.clone()
            });
        }
    }
    out
}

pub type Rect = (f64, f64, f64, f64);

/// 역할이 차지하는 칸 영역(x0, y0, x1, y1, y 아래). `gen_ink_fixtures.py`의 배치 영역을 단순화했다.
/// 초성 그룹은 세로와 가로·섞임으로만 나뉘므로 가로·섞임의 초성 영역은 같다.
pub fn regions(s: Syllable, role: Role) -> Vec<Rect> {
    let fin = s.has_final();
    let vowel = s.layout().vowel;
    match (role, vowel) {
        (Role::L, VowelLayout::Vertical) => vec![(0.10, 0.15, 0.40, if fin { 0.45 } else { 0.75 })],
        (Role::L, _) => vec![(0.15, 0.08, 0.55, 0.28)],
        (Role::V, VowelLayout::Vertical) => vec![(0.60, 0.08, 0.85, if fin { 0.60 } else { 0.90 })],
        (Role::V, VowelLayout::Horizontal) => vec![(0.10, 0.35, 0.90, 0.55)],
        (Role::V, VowelLayout::Mixed) => {
            vec![(0.10, 0.36, 0.55, 0.55), (0.65, 0.05, 0.85, if fin { 0.60 } else { 0.90 })]
        }
        (Role::T, _) => vec![(0.20, 0.68, 0.80, 0.92)],
    }
}

/// Z자 샘플: 가운데를 가로지르므로 영역을 키우면 칸 안의 다른 자모와 반드시 만난다.
pub fn z(template: &Stroke, (x0, y0, x1, y1): Rect) -> Vec<InkSample> {
    [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
        .iter()
        .enumerate()
        .map(|(i, &(x, y))| InkSample { x, y, t_ms: i as f64 * 16.0, ..template.samples[0] })
        .collect()
}
