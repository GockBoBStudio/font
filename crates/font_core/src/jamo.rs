//! 현대 한글 완성형 분해·조합과 배치 분류. Unicode 16.0 §3.12.
//!
//! 내부 ID는 역할과 인덱스를 쓴다. 호환 자모 문자(`ㄱ` 등)는 표시용이다.

use ink_contract::{SyllableLayout, VowelLayout};

pub const SYLLABLE_BASE: u32 = 0xAC00;
pub const SYLLABLE_LAST: u32 = 0xD7A3;
pub const L_COUNT: u8 = 19;
pub const V_COUNT: u8 = 21;
/// 종성 없음(0) 포함.
pub const T_COUNT: u8 = 28;
pub const SYLLABLE_COUNT: u32 = L_COUNT as u32 * V_COUNT as u32 * T_COUNT as u32;

/// 표시용 호환 자모. Unicode 인덱스 순서.
pub const L_CHARS: [char; 19] =
    ['ㄱ', 'ㄲ', 'ㄴ', 'ㄷ', 'ㄸ', 'ㄹ', 'ㅁ', 'ㅂ', 'ㅃ', 'ㅅ', 'ㅆ', 'ㅇ', 'ㅈ', 'ㅉ', 'ㅊ', 'ㅋ', 'ㅌ', 'ㅍ', 'ㅎ'];
pub const V_CHARS: [char; 21] = [
    'ㅏ', 'ㅐ', 'ㅑ', 'ㅒ', 'ㅓ', 'ㅔ', 'ㅕ', 'ㅖ', 'ㅗ', 'ㅘ', 'ㅙ', 'ㅚ', 'ㅛ', 'ㅜ', 'ㅝ', 'ㅞ', 'ㅟ', 'ㅠ', 'ㅡ',
    'ㅢ', 'ㅣ',
];
/// 인덱스 0(없음)은 `None`.
pub const T_CHARS: [Option<char>; 28] = [
    None,
    Some('ㄱ'),
    Some('ㄲ'),
    Some('ㄳ'),
    Some('ㄴ'),
    Some('ㄵ'),
    Some('ㄶ'),
    Some('ㄷ'),
    Some('ㄹ'),
    Some('ㄺ'),
    Some('ㄻ'),
    Some('ㄼ'),
    Some('ㄽ'),
    Some('ㄾ'),
    Some('ㄿ'),
    Some('ㅀ'),
    Some('ㅁ'),
    Some('ㅂ'),
    Some('ㅄ'),
    Some('ㅅ'),
    Some('ㅆ'),
    Some('ㅇ'),
    Some('ㅈ'),
    Some('ㅊ'),
    Some('ㅋ'),
    Some('ㅌ'),
    Some('ㅍ'),
    Some('ㅎ'),
];

/// 겹받침 11종과 이루는 홑받침(앞, 뒤). 쌍받침 ㄲ·ㅆ는 한 자모라 넣지 않는다.
const COMPOUND_FINALS: [(char, char, char); 11] = [
    ('ㄳ', 'ㄱ', 'ㅅ'),
    ('ㄵ', 'ㄴ', 'ㅈ'),
    ('ㄶ', 'ㄴ', 'ㅎ'),
    ('ㄺ', 'ㄹ', 'ㄱ'),
    ('ㄻ', 'ㄹ', 'ㅁ'),
    ('ㄼ', 'ㄹ', 'ㅂ'),
    ('ㄽ', 'ㄹ', 'ㅅ'),
    ('ㄾ', 'ㄹ', 'ㅌ'),
    ('ㄿ', 'ㄹ', 'ㅍ'),
    ('ㅀ', 'ㄹ', 'ㅎ'),
    ('ㅄ', 'ㅂ', 'ㅅ'),
];

/// 종성 인덱스가 겹받침이면 앞·뒤 홑받침의 종성 인덱스.
pub fn compound_final_parts(t: u8) -> Option<(u8, u8)> {
    let index = |c: char| T_CHARS.iter().position(|&x| x == Some(c)).unwrap() as u8;
    let ch = T_CHARS.get(t as usize).copied().flatten()?;
    COMPOUND_FINALS.iter().find(|&&(c, ..)| c == ch).map(|&(_, a, b)| (index(a), index(b)))
}

/// 분해된 음절. `t == 0`이면 받침 없음.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct Syllable {
    pub l: u8,
    pub v: u8,
    pub t: u8,
}

impl Syllable {
    pub fn new(l: u8, v: u8, t: u8) -> Option<Self> {
        (l < L_COUNT && v < V_COUNT && t < T_COUNT).then_some(Self { l, v, t })
    }

    pub fn decompose(cp: u32) -> Option<Self> {
        if !(SYLLABLE_BASE..=SYLLABLE_LAST).contains(&cp) {
            return None;
        }
        let s = cp - SYLLABLE_BASE;
        let (vt, t) = (V_COUNT as u32 * T_COUNT as u32, T_COUNT as u32);
        Some(Self { l: (s / vt) as u8, v: (s % vt / t) as u8, t: (s % t) as u8 })
    }

    pub fn codepoint(self) -> u32 {
        SYLLABLE_BASE + (self.l as u32 * V_COUNT as u32 + self.v as u32) * T_COUNT as u32 + self.t as u32
    }

    pub fn to_char(self) -> char {
        char::from_u32(self.codepoint()).expect("완성형 범위")
    }

    pub fn has_final(self) -> bool {
        self.t != 0
    }

    pub fn layout(self) -> SyllableLayout {
        SyllableLayout { vowel: vowel_layout(self.v), has_final: self.has_final() }
    }

    /// 전체 11,172자를 코드포인트 순으로 순회한다.
    pub fn all() -> impl Iterator<Item = Self> {
        (SYLLABLE_BASE..=SYLLABLE_LAST).map(|cp| Self::decompose(cp).unwrap())
    }
}

/// 중성 인덱스의 배치 방향.
pub fn vowel_layout(v: u8) -> VowelLayout {
    match V_CHARS[v as usize] {
        'ㅏ' | 'ㅐ' | 'ㅑ' | 'ㅒ' | 'ㅓ' | 'ㅔ' | 'ㅕ' | 'ㅖ' | 'ㅣ' => VowelLayout::Vertical,
        'ㅗ' | 'ㅛ' | 'ㅜ' | 'ㅠ' | 'ㅡ' => VowelLayout::Horizontal,
        _ => VowelLayout::Mixed,
    }
}

/// 초성 재사용에 쓰는 모음 묶음 6개. 초성의 위치·크기는 뒤따르는 모음에 따라 달라서, 같은 묶음의 모음끼리만 초성 조각을
/// 제자리(오프셋 0)로 재사용한다. 폰트 205종을 잰 결과(`experiments/composition-level/FINDINGS.md` 「모음 묶음 측정」)로 정했다.
/// 인덱스는 `V_CHARS` 순서가 아니라 아래 표의 순서다.
pub const INITIAL_VOWEL_GROUPS: [&str; 6] = ["ㅏㅐㅑㅒㅓㅔㅕㅖㅣ", "ㅗㅛ", "ㅜㅠ", "ㅡ", "ㅘㅙㅚㅢ", "ㅝㅞㅟ"];
pub const INITIAL_VOWEL_GROUP_COUNT: u8 = INITIAL_VOWEL_GROUPS.len() as u8;
/// 사용자에게 보이는 묶음 이름. 첫 묶음은 모음이 많아 대표 셋만 쓴다.
pub const INITIAL_VOWEL_GROUP_NAMES: [&str; 6] = ["ㅏㅓㅣ 등", "ㅗㅛ", "ㅜㅠ", "ㅡ", "ㅘㅙㅚㅢ", "ㅝㅞㅟ"];

/// 초성 조각의 출처로 피할 모음과 대신 쓸 같은 묶음의 중심 모음(`(피할 모음, 대신 쓸 모음)`). 같은 묶음이어도 초성의 위치·크기는
/// 모음마다 다르다. 측정(`experiments/composition-level/output/vowel_groups_report.txt`)에서 묶음 중심에서 0.1 넘게 먼 것만 적는다:
/// ㅢ는 ㅘ와 0.11이고 ㅙ·ㅚ는 ㅘ와 0.04 이하다. 폭이 넓은 초성(ㄲ)이 ㅢ 옆에서 뗀 모양으로 ㅙ 앞에 놓이면 ㅐ 줄기를 덮는다.
pub const INITIAL_SOURCE_AVOID: [(char, char); 1] = [('ㅢ', 'ㅘ')];

/// 중성 인덱스가 속한 초성 모음 묶음(0..6).
pub fn initial_vowel_group(v: u8) -> u8 {
    let c = V_CHARS[v as usize];
    INITIAL_VOWEL_GROUPS.iter().position(|g| g.contains(c)).expect("모든 모음은 한 묶음에 든다") as u8
}

/// 초성 형태 그룹: 모음 묶음 6개 × 받침 유무. 음절 배치 6종(`vowel_layout`)과 다르다.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct InitialGroup {
    pub vowel_group: u8,
    pub has_final: bool,
}

impl InitialGroup {
    pub fn of(s: Syllable) -> Self {
        Self { vowel_group: initial_vowel_group(s.v), has_final: s.has_final() }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn group_of(c: char) -> u8 {
        initial_vowel_group(V_CHARS.iter().position(|&x| x == c).unwrap() as u8)
    }

    #[test]
    fn every_vowel_is_in_exactly_one_initial_group() {
        for c in V_CHARS {
            let owners = INITIAL_VOWEL_GROUPS.iter().filter(|g| g.contains(c)).count();
            assert_eq!(owners, 1, "{c}");
        }
        let total: usize = INITIAL_VOWEL_GROUPS.iter().map(|g| g.chars().count()).sum();
        assert_eq!(total, V_COUNT as usize);
        assert_eq!(INITIAL_VOWEL_GROUP_COUNT as usize, INITIAL_VOWEL_GROUP_NAMES.len());
    }

    #[test]
    fn initial_groups_follow_the_measured_vowel_clusters() {
        // 측정 결과(FINDINGS 「모음 묶음 측정」)의 묶음. ㅡ는 단독, ㅝㅞㅟ는 ㅘ류와 따로.
        let same = |s: &str| s.chars().map(group_of).collect::<std::collections::BTreeSet<_>>().len() == 1;
        assert!(same("ㅏㅐㅑㅒㅓㅔㅕㅖㅣ"));
        assert!(same("ㅗㅛ") && same("ㅜㅠ") && same("ㅘㅙㅚㅢ") && same("ㅝㅞㅟ"));
        assert_ne!(group_of('ㅗ'), group_of('ㅜ'));
        assert_ne!(group_of('ㅘ'), group_of('ㅝ'));
        assert_eq!(INITIAL_VOWEL_GROUPS[group_of('ㅡ') as usize], "ㅡ");
        // 묶음은 배치보다 잘다: 한 묶음 안의 모음은 모두 같은 배치다.
        for g in INITIAL_VOWEL_GROUPS {
            let layouts: std::collections::BTreeSet<_> =
                g.chars().map(|c| vowel_layout(V_CHARS.iter().position(|&x| x == c).unwrap() as u8)).collect();
            assert_eq!(layouts.len(), 1, "{g}");
        }
    }
}
