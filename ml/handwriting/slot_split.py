"""AI가 만든 음절 이미지에서 빠진 자모 조각(슬롯)을 떼어 낼 수 있는지 센다(조각 방식 1단계, ML_PLAN 「앱 먼저」).

앱용 떼기는 Rust `font_core::split`이 이 파일의 `role_masks`·`split`을 옮긴 것이다(`scripts/gen_split_fixtures.py`가 이 코드로 기준 데이터를 만든다).

    PYTORCH_ENABLE_MPS_FALLBACK=1 uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' --with scipy \
        --with torch --with torchvision --with fonttools --with sconf --with tqdm --with h5py --with fire \
        python ml/handwriting/slot_split.py <참고 ttf> [--name howl]

- 참고: TTF에서 AI 참고 36자(`ml/splits/chars.json`의 `ref`)만 쓴다. 36자가 덮는 슬롯 밖이 "빠진 슬롯"이다(199개 중 122개).
- 후보: 빠진 슬롯을 가진 KS X 1001 음절을 DM-Font로 모두 만든다. KS X 1001에 없는 슬롯은 11,172자에서 슬롯당
  `EXTRA_PER_SLOT`자까지 채운다(학습 밖 음절이라 품질은 따로 본다).
- 역할 구역: 안내 글자와 같은 방법(`scripts/gen_guide.py`, Noto 자모 글리프)으로 음절마다 초·중·종성 구역을 구하고,
  Noto 잉크 상자 기준 비율로 생성 이미지의 잉크 상자에 옮긴다.
- 떼어 내기: 생성 이미지의 연결 덩어리마다 픽셀이 가장 많이 든 구역의 역할을 준다. 목표 역할이 "깔끔하다"는 것은
  목표 구역에 픽셀이 `TOUCH` 이상 든 덩어리가 모두 목표 구역에 `PURE` 이상 들어 있고, 음절의 모든 역할이 덩어리를
  하나 이상 받은 것이다(자모가 붙어 한 덩어리가 된 글자를 거른다).
- 결과: ml/runs/handwriting/slots_<name>/ (report.txt, slots.csv, pieces.png: 슬롯마다 깔끔한 후보 중
  대표 조각 하나(`representative`), 빨강은 깔끔한 후보가 없어 첫 후보를 그대로 둔 것)
"""

import argparse
import collections
import csv
import io
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "scripts"))
import dmfont_try as dm  # noqa: E402
import gen_guide as guide  # noqa: E402

INK = 128  # 이보다 어두우면 잉크
MIN_PIXELS = 6  # 이보다 작은 덩어리는 잡티
TOUCH = 0.15
PURE = 0.85
EXTRA_PER_SLOT = 30  # KS X 1001 밖에서 채울 때 슬롯당 후보 수
LAYOUT = {"vertical": set("ㅏㅐㅑㅒㅓㅔㅕㅖㅣ"), "horizontal": set("ㅗㅛㅜㅠㅡ")}
V_CHARS = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"


def decompose(ch: str) -> tuple[int, int, int, str]:
    k = ord(ch) - 0xAC00
    l, v, t = k // 588, (k % 588) // 28, k % 28
    layout = next((name for name, vs in LAYOUT.items() if V_CHARS[v] in vs), "mixed")
    return l, v, t, layout


def slot_table() -> dict[str, dict[str, str]]:
    """음절 → {역할: 슬롯}. 슬롯 규칙은 Rust(`coverage::slots`)에서 받는다."""
    out = subprocess.run(["cargo", "run", "-q", "-p", "font_core", "--example", "syllable_slots"],
                         cwd=ROOT, check=True, capture_output=True, text=True).stdout
    table = collections.defaultdict(dict)
    for line in out.splitlines():
        ch, role, slot = line.split("\t")
        table[ch][role] = slot
    return table


def subset_ttf(path: Path, chars: str) -> bytes:
    font = TTFont(str(path))
    s = Subsetter(Options())
    s.populate(text=chars)
    s.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    return buf.getvalue()


def noto_regions(chars: list[str]) -> dict[str, tuple[list, tuple]]:
    """음절 → (역할 구역 [L, V, (T)], Noto 잉크 상자). 칸 좌표. 구역을 못 구한 음절(자모가 겹치는 모양)은 뺀다."""
    table = {ch: decompose(ch) for ch in chars}
    pieces, glyphs = guide.shape(table)
    shift = (guide.UPM - guide.ADVANCE) / 2
    out = {}
    for ch, p in pieces.items():
        boxes = [[((x0 + dx + shift) / guide.UPM, (guide.ASCENT - y1) / guide.UPM, (x1 + dx + shift) / guide.UPM,
                   (guide.ASCENT - y0) / guide.UPM) for x0, y0, x1, y1 in guide.contour_bounds(glyphs, name)]
                 for name, dx in p]
        try:
            regions = guide.partition(ch, table[ch][3], boxes)
        except AssertionError:
            continue
        out[ch] = (regions, guide.union([b for bs in boxes for b in bs]))
    return out


def role_masks(regions, noto_box, img: np.ndarray) -> list[np.ndarray] | None:
    """칸 좌표 구역을 생성 이미지 좌표로 옮긴 역할별 마스크. 잉크가 없으면 None."""
    ys, xs = np.nonzero(img < INK)
    if len(xs) == 0:
        return None
    gx0, gx1, gy0, gy1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    nx0, ny0, nx1, ny1 = noto_box
    h, w = img.shape
    yy, xx = np.mgrid[0:h, 0:w] + 0.5
    # 생성 이미지 픽셀 → Noto 칸 좌표
    cx = nx0 + (xx - gx0) / max(gx1 - gx0, 1) * (nx1 - nx0)
    cy = ny0 + (yy - gy0) / max(gy1 - gy0, 1) * (ny1 - ny0)
    masks = []
    for rects in regions:
        m = np.zeros_like(img, dtype=bool)
        for x0, y0, x1, y1 in rects:
            # 칸 끝 구역은 칸 밖까지 넓힌다(생성 글자가 Noto보다 삐져나올 수 있다).
            x0, y0 = (-9 if x0 <= 0 else x0), (-9 if y0 <= 0 else y0)
            x1, y1 = (9 if x1 >= 1 else x1), (9 if y1 >= 1 else y1)
            m |= (cx >= x0) & (cx < x1) & (cy >= y0) & (cy < y1)
        masks.append(m)
    return masks


def split(img: np.ndarray, masks: list[np.ndarray]) -> tuple[list[bool], list[np.ndarray]]:
    """역할마다 (깔끔한가, 떼어 낸 잉크 마스크)."""
    ink = img < INK
    labels, n = ndimage.label(ink, structure=np.ones((3, 3)))
    sizes = ndimage.sum(ink, labels, range(1, n + 1))
    comps = [labels == k + 1 for k in range(n) if sizes[k] >= MIN_PIXELS]
    fractions = [[(c & m).sum() / c.sum() for m in masks] for c in comps]
    owner = [int(np.argmax(f)) for f in fractions]
    every_role = set(owner) == set(range(len(masks)))
    clean, pieces = [], []
    for r in range(len(masks)):
        touching = [f for f in fractions if f[r] >= TOUCH]
        clean.append(every_role and bool(touching) and all(f[r] >= PURE for f in touching))
        piece = np.zeros_like(ink)
        for c, o in zip(comps, owner):
            if o == r:
                piece |= c
        pieces.append(piece)
    return clean, pieces


def representative(pieces: list[np.ndarray]) -> int:
    """다른 후보와 가장 비슷한 조각(잉크 상자로 맞춰 32×32로 줄인 IoU 평균이 가장 큰 것). 일부가 떨어져 나간 조각을 피한다."""
    if len(pieces) <= 2:
        return 0
    norm = []
    for p in pieces:
        ys, xs = np.nonzero(p)
        crop = Image.fromarray((p[ys.min():ys.max() + 1, xs.min():xs.max() + 1] * 255).astype(np.uint8))
        norm.append(np.asarray(crop.resize((32, 32))) > 127)
    score = [np.mean([(a & b).sum() / max((a | b).sum(), 1) for b in norm if b is not a]) for a in norm]
    return int(np.argmax(score))


class Collected:
    """`collect` 결과. `per_slot`: 빠진 슬롯 → [(음절, 역할, 깔끔한가, 조각 마스크)]."""

    def __init__(self, **kw):
        self.__dict__.update(kw)


def collect(ttf: Path) -> Collected:
    """참고 36자로 빠진 슬롯의 후보 음절을 만들고 조각을 떼어 낸다."""
    refs = "".join(json.loads((ROOT / "ml/splits/chars.json").read_text())["ref"])
    slots = slot_table()
    ks = [c for c in dm.ks_x_1001() if c not in refs]
    covered = {s for c in refs for s in slots[c].values()}
    universe = {s for c in slots for s in slots[c].values()}
    missing = universe - covered
    candidates = [c for c in ks if any(s in missing for s in slots[c].values())]
    # KS X 1001에 후보가 없는 슬롯(섞임 배치 겹받침 등)은 11,172자에서 채운다. 학습은 KS X 1001로만 했다.
    in_ks = {s for c in candidates for s in slots[c].values()}
    extra = collections.defaultdict(list)
    for c in slots:
        for s in slots[c].values():
            if s in missing and s not in in_ks and c not in refs and len(extra[s]) < EXTRA_PER_SLOT:
                extra[s].append(c)
    non_ks = sorted({c for cs in extra.values() for c in cs})
    candidates += non_ks

    written = dm.render(subset_ttf(ttf, refs))
    assert set(written) == set(refs), f"참고 글자가 폰트에 없음: {set(refs) - set(written)}"
    gen = dm.load_gen()
    out = dm.generate(gen, written, candidates)
    regions = noto_regions(candidates)

    per_slot = collections.defaultdict(list)
    for ch in candidates:
        if ch not in regions:
            continue
        img = np.asarray(out[ch])
        masks = role_masks(*regions[ch], img)
        if masks is None:
            continue
        clean, pieces = split(img, masks)
        for role, ok, piece in zip("LVT", clean, pieces):
            slot = slots[ch].get(role)
            if slot in missing:
                per_slot[slot].append((ch, role, ok, piece))
    return Collected(refs=refs, universe=universe, covered=covered, missing=missing, candidates=candidates,
                     non_ks=non_ks, extra=extra, images=out, regions=regions, per_slot=per_slot)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ttf", type=Path)
    ap.add_argument("--name", default=None)
    args = ap.parse_args()
    name = args.name or args.ttf.stem
    c = collect(args.ttf)
    refs, universe, covered, missing = c.refs, c.universe, c.covered, c.missing
    candidates, non_ks, extra, regions = c.candidates, c.non_ks, c.extra, c.regions
    per_slot = {slot: [(ch, ok, piece) for ch, _, ok, piece in cands] for slot, cands in c.per_slot.items()}

    run = ROOT / f"ml/runs/handwriting/slots_{name}"
    run.mkdir(parents=True, exist_ok=True)
    rows = []
    for slot in sorted(missing):
        cands = per_slot.get(slot, [])
        good = [c for c, ok, _ in cands if ok]
        rows.append((slot, len(cands), len(good), "".join(good[:12])))
    with open(run / "slots.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["slot", "candidates", "clean", "clean_examples"])
        w.writerows(rows)

    # 슬롯마다 떼어 낸 조각 하나(검정: 깔끔, 빨강: 깔끔한 후보가 없어 첫 후보를 그대로). 12열.
    cell, cols = 96, 12
    sheet = Image.new("RGB", (cols * cell, ((len(rows) + cols - 1) // cols) * (cell + 14)), "white")
    draw = ImageDraw.Draw(sheet)
    label = ImageFont.truetype(str(guide.SOURCE), 11)
    for i, (slot, *_rest) in enumerate(rows):
        cands = per_slot.get(slot, [])
        good = [c for c in cands if c[1] and c[2].any()]
        pick = good[representative([c[2] for c in good])] if good else (cands[0] if cands else None)
        x, y = (i % cols) * cell, (i // cols) * (cell + 14)
        if pick:
            ch, ok, piece = pick
            rgb = np.full(piece.shape + (3,), 255, np.uint8)
            rgb[piece] = (0, 0, 0) if ok else (220, 0, 0)
            sheet.paste(Image.fromarray(rgb).resize((cell - 4, cell - 4)), (x + 2, y))
            draw.text((x + 2, y + cell - 4), f"{i} {ch}", font=label, fill=(0, 0, 0) if ok else (220, 0, 0))
    sheet.save(run / "pieces.png")

    by_role = collections.Counter()
    ok_role = collections.Counter()
    for slot, n, good, _ in rows:
        role = slot.split()[0]
        by_role[role] += 1
        ok_role[role] += good > 0
    report = [
        f"참고 {len(refs)}자({args.ttf.name}), 슬롯 {len(universe)}개 중 참고가 덮는 {len(covered)}개, 빠진 {len(missing)}개",
        f"후보 음절 {len(candidates)}자(KS X 1001 밖 {len(non_ks)}자: 슬롯 {len(extra)}개), 역할 구역을 구한 음절 {sum(c in regions for c in candidates)}자",
        f"깔끔한 후보가 하나 이상인 빠진 슬롯: {sum(ok_role.values())}/{len(missing)}",
        *(f"  {role}: {ok_role[role]}/{by_role[role]}" for role in ("초성", "중성", "종성")),
        "깔끔한 후보가 없는 슬롯: " + ", ".join(s for s, n, g, _ in rows if g == 0),
    ]
    (run / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report), f"\n→ {run}", sep="")


if __name__ == "__main__":
    main()
