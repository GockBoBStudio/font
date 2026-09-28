//! 11,172 음절마다 조합에 쓰는 슬롯(`coverage::slots`, `glyphs::MODEL`)을 `음절<TAB>역할<TAB>슬롯` 한 줄씩 출력한다.
//! 역할은 L·V·T. `ml/handwriting/slot_split.py`가 읽는다. 슬롯 규칙을 스크립트에 다시 적지 않게 한다.
//!
//! `cargo run -p font_core --example syllable_slots`

use font_core::{coverage::slots, glyphs::MODEL, jamo::Syllable};

fn main() {
    for s in Syllable::all() {
        for (slot, role) in slots(s, MODEL).into_iter().zip(["L", "V", "T"]) {
            println!("{}\t{role}\t{slot}", s.to_char());
        }
    }
}
