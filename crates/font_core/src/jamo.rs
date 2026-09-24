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

/// 초성 형태 그룹(4그룹 가설): 세로 / 가로·섞임 × 받침 유무.
/// 음절 배치 6종과 다르다. 가로와 섞임은 초성 형태를 공유한다는 실험 관찰에 근거한다.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct InitialGroup {
    pub vertical: bool,
    pub has_final: bool,
}

impl InitialGroup {
    pub fn of(s: Syllable) -> Self {
        Self { vertical: vowel_layout(s.v) == VowelLayout::Vertical, has_final: s.has_final() }
    }
}
