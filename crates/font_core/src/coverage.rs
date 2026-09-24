//! 컴포넌트 슬롯과 입력 표본 목록. `scripts/build_sample_list.py`의 포팅이며,
//! `fixtures/jamo/`의 골든 데이터로 동일성을 검증한다.

use std::{collections::BTreeSet, fmt};

use ink_contract::VowelLayout;

use crate::jamo::{vowel_layout, InitialGroup, Syllable, L_CHARS, L_COUNT, T_CHARS, T_COUNT, V_CHARS};

/// 폰트 생성에 필요한 위치별 자모 조건.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum Slot {
    Initial {
        l: u8,
        group: InitialGroup,
    },
    Medial {
        v: u8,
        has_final: bool,
    },
    /// `layout`이 `None`이면 배치와 무관하게 공유하는 축소 모델.
    Final {
        t: u8,
        layout: Option<VowelLayout>,
    },
}

/// 사용자 안내·보고서용 표기. 예: `초성 ㄱ(세로·받침)`, `중성 ㅏ(받침 없음)`, `종성 ㄱ(세로)`.
impl fmt::Display for Slot {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let finals = |has: bool| if has { "받침" } else { "받침 없음" };
        match *self {
            Slot::Initial { l, group } => {
                let shape = if group.vertical { "세로" } else { "가로·섞임" };
                write!(f, "초성 {}({shape}·{})", L_CHARS[l as usize], finals(group.has_final))
            }
            Slot::Medial { v, has_final } => write!(f, "중성 {}({})", V_CHARS[v as usize], finals(has_final)),
            Slot::Final { t, layout } => {
                write!(f, "종성 {}", T_CHARS[t as usize].unwrap_or('?'))?;
                match layout {
                    None => Ok(()),
                    Some(VowelLayout::Vertical) => f.write_str("(세로)"),
                    Some(VowelLayout::Horizontal) => f.write_str("(가로)"),
                    Some(VowelLayout::Mixed) => f.write_str("(섞임)"),
                }
            }
        }
    }
}

/// 종성을 배치별로 구분할지 여부.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FinalModel {
    /// 현행 설계: 종성 27종 × 배치 3종.
    PerLayout,
    /// 축소 실험: 종성 27종을 배치와 무관하게 재사용.
    Shared,
}

/// 음절 하나가 제공하는 슬롯.
pub fn slots(s: Syllable, model: FinalModel) -> Vec<Slot> {
    let mut out =
        vec![Slot::Initial { l: s.l, group: InitialGroup::of(s) }, Slot::Medial { v: s.v, has_final: s.has_final() }];
    if s.has_final() {
        let layout = match model {
            FinalModel::PerLayout => Some(vowel_layout(s.v)),
            FinalModel::Shared => None,
        };
        out.push(Slot::Final { t: s.t, layout });
    }
    out
}

/// 전체 11,172자가 요구하는 슬롯 집합.
pub fn universe(model: FinalModel) -> BTreeSet<Slot> {
    Syllable::all().flat_map(|s| slots(s, model)).collect()
}

pub fn covered(samples: &[Syllable], model: FinalModel) -> BTreeSet<Slot> {
    samples.iter().flat_map(|&s| slots(s, model)).collect()
}

/// 입력 표본 묶음(A–G).
#[derive(Debug, Clone)]
pub struct SampleGroup {
    pub id: char,
    pub syllables: Vec<Syllable>,
    /// 모음 배치별 받침 보완 그룹(E–G). A–D만으로는 받침 슬롯이 비어 전체 음절을 만들 수 없다.
    pub supplementary: bool,
}

fn l_index(c: char) -> u8 {
    L_CHARS.iter().position(|&x| x == c).unwrap() as u8
}

fn v_indices(chars: &str) -> Vec<u8> {
    chars.chars().map(|c| V_CHARS.iter().position(|&x| x == c).unwrap() as u8).collect()
}

/// 실험용 입력 표본 목록. A–D는 기본(76자), E–G는 배치별 받침 보완(43자).
pub fn sample_groups() -> Vec<SampleGroup> {
    let order: Vec<u8> = "ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎㄲㄸㅃㅆㅉ".chars().map(l_index).collect();
    let vert = v_indices("ㅏㅑㅓㅕㅣㅐㅔㅒㅖ");
    let horiz = v_indices("ㅗㅛㅜㅠㅡ");
    let mix = v_indices("ㅘㅙㅚㅝㅞㅟㅢ");
    let other: Vec<u8> = horiz.iter().chain(&mix).copied().collect();
    let syl = |l: u8, v: u8, t: usize| Syllable::new(l, v, t as u8).unwrap();

    let mut groups = vec![
        SampleGroup {
            id: 'A',
            syllables: order.iter().enumerate().map(|(i, &l)| syl(l, vert[i % 9], 0)).collect(),
            supplementary: false,
        },
        SampleGroup {
            id: 'B',
            syllables: order.iter().enumerate().map(|(i, &l)| syl(l, other[i % 12], 0)).collect(),
            supplementary: false,
        },
        SampleGroup {
            id: 'C',
            syllables: order.iter().enumerate().map(|(i, &l)| syl(l, vert[(i + 3) % 9], i + 1)).collect(),
            supplementary: false,
        },
        SampleGroup {
            id: 'D',
            syllables: order.iter().enumerate().map(|(i, &l)| syl(l, other[(i + 5) % 12], i + 9)).collect(),
            supplementary: false,
        },
    ];
    let base: Vec<Syllable> = groups.iter().flat_map(|g| g.syllables.clone()).collect();
    for (id, kind, vowels) in
        [('E', VowelLayout::Vertical, &vert), ('F', VowelLayout::Horizontal, &horiz), ('G', VowelLayout::Mixed, &mix)]
    {
        let used: BTreeSet<u8> =
            base.iter().filter(|s| s.has_final() && vowel_layout(s.v) == kind).map(|s| s.t).collect();
        let missing = (1..T_COUNT).filter(|t| !used.contains(t));
        let syllables = missing
            .enumerate()
            .map(|(i, t)| syl(order[(i + 5) % L_COUNT as usize], vowels[i % vowels.len()], t as usize))
            .collect();
        groups.push(SampleGroup { id, syllables, supplementary: true });
    }
    groups
}
