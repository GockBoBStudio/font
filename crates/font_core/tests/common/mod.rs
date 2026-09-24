//! 테스트 공용: 표본 목록 A–G의 역할마다 합성 획을 넣는다.

use font_core::{coverage::sample_groups, jamo::Syllable};
use ink_contract::{InkSample, Role, Stroke};

pub const A_TO_D: [char; 4] = ['A', 'B', 'C', 'D'];
pub const A_TO_G: [char; 7] = ['A', 'B', 'C', 'D', 'E', 'F', 'G'];

/// 그룹의 첫 표본.
pub fn first_of(group: char) -> Syllable {
    sample_groups().into_iter().find(|g| g.id == group).unwrap().syllables[0]
}

/// `groups`의 표본마다 역할별 획. `shape`가 (음절, 역할, fixture 획)마다 획들의 샘플을 주고, 나머지 필드는 fixture 획을 따른다.
pub fn sample_strokes(groups: &[char], shape: impl Fn(Syllable, Role, &Stroke) -> Vec<Vec<InkSample>>) -> Vec<Stroke> {
    let template = ink_contract::fixtures::strokes("layouts_6.json").remove(0);
    let mut out = Vec::new();
    for s in sample_groups().into_iter().filter(|g| groups.contains(&g.id)).flat_map(|g| g.syllables) {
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
