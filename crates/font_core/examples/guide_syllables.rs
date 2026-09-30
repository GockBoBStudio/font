//! 안내 글꼴·역할 구역을 만들 음절(`coverage::guide_syllables`)을 한 줄에 하나씩 `음절 l v t 배치`로 출력한다.
//! `scripts/gen_guide.py`가 읽는다. 분해·배치 규칙을 스크립트에 다시 적지 않게 한다.
//!
//! `cargo run -p font_core --example guide_syllables`
//!
//! `--all`이면 11,172자 전부를 출력한다(`scripts/gen_role_table.py`, 떼기 `split`의 역할 구역 표).

use ink_contract::VowelLayout;

fn main() {
    let syllables = if std::env::args().any(|a| a == "--all") {
        font_core::jamo::Syllable::all().collect()
    } else {
        font_core::coverage::guide_syllables()
    };
    for s in syllables {
        let layout = match s.layout().vowel {
            VowelLayout::Vertical => "vertical",
            VowelLayout::Horizontal => "horizontal",
            VowelLayout::Mixed => "mixed",
        };
        println!("{} {} {} {} {layout}", s.to_char(), s.l, s.v, s.t);
    }
}
