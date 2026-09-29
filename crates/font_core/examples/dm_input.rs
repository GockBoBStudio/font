//! 쓴 글자 TTF → 기기 안 AI 생성 입력(`dm_input.bin`, `font_core::dm_input`). `ml/ondevice/make_input.py`를 대신한다.
//!
//!     cargo run --release -p font_core --example dm_input -- target/handwriting/ai36.ttf ml/runs/ondevice/dm_input_rust.bin [단계 덤프 폴더]
//!
//! 단계 덤프 폴더를 주면 글자마다 `<코드 포인트>.roi`(그림 상자 회색조)와 `stages.tsv`(그림 상자·오프셋·잉크 상자)를 쓴다.

use std::{fs, path::PathBuf};

fn main() {
    let args: Vec<PathBuf> = std::env::args_os().skip(1).map(Into::into).collect();
    let [ttf, out, rest @ ..] = args.as_slice() else {
        eprintln!("사용법: dm_input <ttf> <출력 bin> [단계 덤프 폴더]");
        std::process::exit(2);
    };
    let bytes = fs::read(ttf).expect("TTF 읽기");
    let t = std::time::Instant::now();
    let input = font_core::dm_input::prepare(&bytes).expect("입력 만들기");
    let took = t.elapsed();
    fs::write(out, input.to_bytes()).expect("쓰기");
    let p = input.placement;
    println!(
        "참고 {}자, 만들 글자 {}자, 변환 ({:.4}, {:.4}, {:.4}, {:.4}), {:.0}ms",
        input.refs.len(),
        input.targets.len(),
        p.x0,
        p.y0,
        p.sx,
        p.sy,
        took.as_secs_f64() * 1000.0
    );
    if let Some(dir) = rest.first() {
        fs::create_dir_all(dir).expect("폴더");
        let mut tsv = String::from("cp\troi_w\troi_h\toff_x\toff_y\tink_x\tink_y\tink_w\tink_h\n");
        for s in font_core::dm_input::debug_stages(&bytes).expect("단계") {
            let (cp, roi, off, ink) = (s.ch as u32, s.roi, s.offset, s.ink);
            tsv += &format!(
                "{cp}\t{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}\n",
                roi.0, roi.1, off.0, off.1, ink.0, ink.1, ink.2, ink.3
            );
            fs::write(dir.join(format!("{cp}.roi")), s.pixels).expect("쓰기");
        }
        fs::write(dir.join("stages.tsv"), tsv).expect("쓰기");
    }
}
