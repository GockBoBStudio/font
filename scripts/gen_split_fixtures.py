"""떼기 `font_core::split`의 기준 데이터를 파이썬 원본(`ml/handwriting/slot_split.py`)으로 만든다.

- `fixtures/split/golden.json`: 실제 AI 생성 음절 이미지(`ml/runs/handwriting/dm_44/glyphs`, DM-Font 출력)에서 배치·받침·깔끔함별
  대표를 골라 (잉크 비트, 역할별 깔끔함, 역할별 조각 sha256)을 담는다. 이미지는 잉크(<128) 여부만 쓰므로 1비트로 담는다
  (픽셀 i → 바이트 i//8의 i%8번째 비트, 즉 numpy `packbits(bitorder="little")`).
- `--all`: 생성 이미지 전부를 `target/split/all.dmf`(`ai_font::parse_images` 형식)와 파이썬 판정 `target/split/all_python.tsv`로 쓴다.
  `cargo run -p font_core --release --example split_report -- target/split/all.dmf`의 출력과 `diff`로 비교한다.

역할 구역은 `scripts/gen_role_table.py`가 만든 `role_table.bin`을 파이썬으로 복원해(`decode`) 원본 `role_masks`에 넣는다.
`slot_split`은 최상단에서 torch를 쓰는 `dmfont_try`를 불러오므로 가짜 모듈로 대신하고 `split`·`role_masks`만 쓴다.

uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' --with scipy --with fonttools python scripts/gen_split_fixtures.py [--all]
"""
import hashlib
import json
import struct
import sys
import types
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.modules["dmfont_try"] = types.ModuleType("dmfont_try")  # torch를 끌어오는 모듈. 떼기 함수는 쓰지 않는다.
import gen_role_table as table  # noqa: E402
import slot_split as py  # noqa: E402

GLYPHS = ROOT / "ml/runs/handwriting/dm_44/glyphs"
OUT = ROOT / "fixtures/split/golden.json"
ALL_DIR = ROOT / "target/split"
PER_KIND = {True: 4, False: 3}  # 배치·받침 칸마다 (전부 깔끔한, 아닌) 대표 수
LAYOUTS = {"vertical": set("ㅏㅐㅑㅒㅓㅔㅕㅖㅣ"), "horizontal": set("ㅗㅛㅜㅠㅡ")}


def packed(mask):
    return np.packbits(mask.reshape(-1), bitorder="little").tobytes()


def run(ch, img, data):
    """(역할 수, 깔끔함, 조각) 또는 None(구역 없음·잉크 없음)."""
    l, v, t, layout = py.decompose(ch)
    got = table.decode(data, ch, layout, t != 0)
    if got is None:
        return None
    masks = py.role_masks(got[0], got[1], img)
    if masks is None:
        return None
    return py.split(img, masks)


def load():
    return {chr(int(p.stem, 16)): np.asarray(Image.open(p).convert("L")) for p in sorted(GLYPHS.glob("*.png"))}


def kind(ch):
    l, v, t, layout = py.decompose(ch)
    return layout, t != 0


def main():
    data = table.TABLE_OUT.read_bytes()
    images = load()
    results = {ch: run(ch, img, data) for ch, img in images.items()}
    chosen, count = [], {}
    for ch in images:  # 코드포인트 순
        r = results[ch]
        k = (kind(ch), r is not None and all(r[0]))
        if r is None or count.get(k, 0) >= PER_KIND[k[1]]:
            continue
        count[k] = count.get(k, 0) + 1
        chosen.append(ch)
    # 겹받침(t가 ㄳ ㄵ ㄶ ㄺ ㄻ ㄼ ㄽ ㄾ ㄿ ㅀ ㅄ)은 따로 더한다.
    compound = [c for c in images if py.decompose(c)[2] in (3, 5, 6, 9, 10, 11, 12, 13, 14, 15, 18)][:6]
    chosen += [c for c in compound if c not in chosen and results[c] is not None]
    cases = []
    for ch in chosen:
        clean, pieces = results[ch]
        cases.append({
            "ch": ch,
            "ink": packed(images[ch] < py.INK).hex(),
            "clean": [bool(c) for c in clean],
            "pieces": [{"count": int(p.sum()), "sha256": hashlib.sha256(packed(p)).hexdigest()} for p in pieces],
        })
    doc = {
        "source": "ml/runs/handwriting/dm_44/glyphs (DM-Font 출력 128x128)",
        "size": 128,
        "constants": {"ink": py.INK, "min_pixels": py.MIN_PIXELS, "touch": py.TOUCH, "pure": py.PURE},
        "cases": cases,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}: 대표 {len(cases)}자, {OUT.stat().st_size // 1024} KB")

    if "--all" in sys.argv:
        ALL_DIR.mkdir(parents=True, exist_ok=True)
        with open(ALL_DIR / "all.dmf", "wb") as f:
            f.write(b"DMF1" + struct.pack("<H4fI", 128, 0.0, 0.0, 1.0, 1.0, len(images)))
            for ch, img in images.items():
                f.write(struct.pack("<I", ord(ch)) + img.astype(np.uint8).tobytes())
        lines = []
        for ch in images:
            r = results[ch]
            lines.append(f"{ch}\t" + ("-" if r is None else "".join("T" if c else "F" for c in r[0])
                                      + "\t" + ",".join(str(int(p.sum())) for p in r[1])))
        (ALL_DIR / "all_python.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"{ALL_DIR.relative_to(ROOT)}: {len(images)}자")


if __name__ == "__main__":
    main()
