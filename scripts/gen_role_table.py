"""11,172 음절마다 역할 구역을 만드는 경계 값을 `crates/font_core/src/role_table.bin`으로 쓴다(떼기 `font_core::split`용).

`scripts/gen_guide.py`가 안내 글자 307자에 하는 일(Noto 자모 글리프의 bbox → `partition`)을 전 음절에 한다. AI가 만든 음절은
어느 글자든 될 수 있어(빠진 슬롯을 덮는 후보) 표가 전부 있어야 한다. 구역은 배치와 경계 셋(x, y, b)으로 정해지므로 사각형을
적지 않고 경계와 Noto 잉크 상자만 담는다.

- 세로: 초성 (0,0,x,b), 중성 (x,0,1,b). 가로: 초성 (0,0,1,y), 중성 (0,y,1,b). 섞임: 초성 (0,0,x,y), 중성 (x,0,1,b)+(0,y,x,b).
  종성은 있으면 (0,b,1,1), 없으면 b=1. 쓰지 않는 경계는 0으로 둔다.
- 음절당 i16 7개(little-endian, 값 ×10000): x, y, b, 잉크 상자 x0 y0 x1 y1. 구역을 못 구한 음절(자모가 겹치는 모양)은 전부 `i16::MIN`.
- 코드포인트 순(U+AC00부터 11,172개). `decode`가 파이썬 쪽 복원(골든 생성 `scripts/gen_split_fixtures.py`가 쓴다).

`python3 scripts/gen_role_table.py` (fontTools, hb-shape 필요, 몇 분 걸린다)
"""
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import gen_guide as guide  # noqa: E402

TABLE_OUT = ROOT / "crates/font_core/src/role_table.bin"
SCALE = 10000
MISSING = -32768
RECORD = struct.Struct("<7h")


def all_syllables():
    out = subprocess.run(["cargo", "run", "-q", "-p", "font_core", "--example", "guide_syllables", "--", "--all"],
                         cwd=ROOT, check=True, capture_output=True, text=True).stdout
    table = {}
    for line in out.splitlines():
        ch, l, v, t, layout = line.split()
        table[ch] = (int(l), int(v), int(t), layout)
    return dict(sorted(table.items()))


def boundaries(layout, regions):
    """`partition` 결과 → (x, y, b). 쓰지 않는 값은 0."""
    l, v = regions[0], regions[1]
    b = v[0][3]
    if layout == "vertical":
        return l[0][2], 0.0, b
    if layout == "horizontal":
        return 0.0, l[0][3], b
    return l[0][2], l[0][3], b


def quantize(x):
    q = round(x * SCALE)
    assert -30000 < q < 30000, x
    return q


def build(chars):
    pieces, glyphs = guide.shape(chars)
    shift = (guide.UPM - guide.ADVANCE) / 2
    records, failed = [], []
    for ch in chars:
        p = pieces[ch]
        boxes = [[((x0 + dx + shift) / guide.UPM, (guide.ASCENT - y1) / guide.UPM, (x1 + dx + shift) / guide.UPM,
                   (guide.ASCENT - y0) / guide.UPM) for x0, y0, x1, y1 in guide.contour_bounds(glyphs, name)]
                 for name, dx in p]
        try:
            regions = guide.partition(ch, chars[ch][3], boxes)
        except AssertionError:
            records.append(RECORD.pack(*[MISSING] * 7))
            failed.append(ch)
            continue
        x, y, b = boundaries(chars[ch][3], regions)
        ink = guide.union([bx for bs in boxes for bx in bs])
        records.append(RECORD.pack(*(quantize(v) for v in (x, y, b, *ink))))
    return b"".join(records), failed


def decode(data, ch, layout, has_final):
    """음절 → (역할 구역 [L, V, (T)], 잉크 상자) 또는 None. `font_core::split`의 복원과 같은 식."""
    x, y, b, *ink = (v / SCALE for v in RECORD.unpack_from(data, (ord(ch) - 0xAC00) * RECORD.size))
    if RECORD.unpack_from(data, (ord(ch) - 0xAC00) * RECORD.size)[0] == MISSING:
        return None
    if layout == "vertical":
        regions = [[(0, 0, x, b)], [(x, 0, 1, b)]]
    elif layout == "horizontal":
        regions = [[(0, 0, 1, y)], [(0, y, 1, b)]]
    else:
        regions = [[(0, 0, x, y)], [(x, 0, 1, b), (0, y, x, b)]]
    if has_final:
        regions.append([(0, b, 1, 1)])
    return regions, tuple(ink)


def main():
    chars = all_syllables()
    data, failed = build(chars)
    TABLE_OUT.write_bytes(data)
    print(f"{len(chars)}자 중 구역을 구한 {len(chars) - len(failed)}자, 못 구한 {len(failed)}자: "
          f"{TABLE_OUT.relative_to(ROOT)} ({len(data) // 1024} KB)")


if __name__ == "__main__":
    main()
