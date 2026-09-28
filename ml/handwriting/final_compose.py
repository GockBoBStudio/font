"""겹받침·쌍받침을 홑받침 조합으로 만들어 재조합 검사로 채점한다(ML_PLAN 「겹받침·쌍받침을 홑받침 조합으로」).

    PYTORCH_ENABLE_MPS_FALLBACK=1 uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' --with scipy \
        --with scikit-image --with freetype-py --with 'transformers<5' --with onnxruntime --with pyyaml \
        --with huggingface_hub --with torch --with torchvision --with fonttools --with sconf --with ruamel.yaml \
        --with tqdm --with h5py --with fire python ml/handwriting/final_compose.py \
        target/handwriting/ai36.ttf target/handwriting/ai36_composed.ttf --name mine

대상: 겹·쌍받침 13종 × 배치 3 = 39슬롯 중 사용자가 직접 쓰지 않은 슬롯. 슬롯마다 방법별로 받침 조각을 만든다.
- `half`: 사용자가 쓴 겹·쌍받침을 좌우 반쪽으로 나눠(잉크 덩어리를 가장 넓은 세로 빈틈에서 가름) 재료로 쓴다.
  ㄲ = ㄱ + ㄱ처럼 반쪽 자리(왼쪽·오른쪽)가 맞는 반쪽을 먼저, 없으면 반대 자리 반쪽을 쓴다.
- `squeeze`: 같은 배치 홑받침 둘(사용자가 쓴 것, 없으면 AI가 고른 조각)을 가로로 반씩 눌러 붙인다(`outline::side_by_side`와 같음).
- `reuse`: 같은 받침을 사용자가 다른 배치에서 쓴 것을 그대로 옮긴다(`SlotPath::Reuse`).
- `ai`: `slot_ocr --select`가 고른 AI 조각(있을 때).
받침 자리(em 격자 상자)는 배치마다 사용자·AI 홑받침 조각 상자의 중앙값에, 사용자가 쓴 겹받침이 홑받침보다 넓은 비율을
곱해 정한다. 조각은 비율을 지켜 자리 반쪽(또는 전체)에 맞춘다. 채점은 `slot_recompose`와 같다: 사용자가 쓴 초·중성과
겹쳐 시험 음절 2자를 만들고 DM-Font 내장 자모 분류기로 목표 받침 확률의 최솟값을 낸다.
결과: ml/runs/handwriting/verify_<name>/final_compose.csv, final_compose.png, final_compose_report.txt
"""

import argparse
import collections
import csv
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import slot_ocr as so  # noqa: E402
import slot_recompose as rc  # noqa: E402
import slot_split as ss  # noqa: E402

E = rc.E
T_CHARS = [None, *"ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"]
PARTS = {"ㄳ": "ㄱㅅ", "ㄵ": "ㄴㅈ", "ㄶ": "ㄴㅎ", "ㄺ": "ㄹㄱ", "ㄻ": "ㄹㅁ", "ㄼ": "ㄹㅂ", "ㄽ": "ㄹㅅ", "ㄾ": "ㄹㅌ",
         "ㄿ": "ㄹㅍ", "ㅀ": "ㄹㅎ", "ㅄ": "ㅂㅅ", "ㄲ": "ㄱㄱ", "ㅆ": "ㅅㅅ"}
LAYOUTS = ["가로", "섞임", "세로"]


def slot_name(t: str, layout: str) -> str:
    return f"종성 {t}({layout})"


def bbox(mask):
    ys, xs = np.nonzero(mask)
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def split_halves(mask):
    """잉크 덩어리를 x 중심 순으로 늘어놓고 가장 넓은 빈틈에서 좌우로 가른다. 덩어리가 하나면 가장 잉크가 적은 세로줄에서."""
    labels, n = ndimage.label(ndimage.binary_dilation(mask, iterations=1), structure=np.ones((3, 3)))
    labels = labels * mask
    comps = [labels == k for k in range(1, n + 1) if (labels == k).any()]
    if len(comps) >= 2:
        order = sorted(comps, key=lambda c: np.nonzero(c)[1].mean())
        edges = [(np.nonzero(c)[1].min(), np.nonzero(c)[1].max()) for c in order]
        gaps = [edges[i + 1][0] - edges[i][1] for i in range(len(order) - 1)]
        cut = int(np.argmax(gaps)) + 1
        return np.any(order[:cut], axis=0), np.any(order[cut:], axis=0)
    x0, _, x1, _ = bbox(mask)
    cols = mask.sum(0)
    lo, hi = x0 + (x1 - x0) // 4, x1 - (x1 - x0) // 4
    cut = lo + int(np.argmin(cols[lo:hi]))
    left = mask.copy()
    left[:, cut:] = False
    return left, mask & ~left


def fit_into(piece, box):
    """조각을 비율 유지로 상자에 맞춰 가운데·아래 정렬한 em 격자 마스크."""
    x0, y0, x1, y1 = bbox(piece)
    crop = Image.fromarray((piece[y0:y1, x0:x1] * 255).astype(np.uint8))
    bx0, by0, bx1, by1 = box
    k = min((bx1 - bx0) / crop.width, (by1 - by0) / crop.height)
    w, h = max(1, round(crop.width * k)), max(1, round(crop.height * k))
    out = Image.new("L", (E, E), 0)
    out.paste(crop.resize((w, h), Image.BILINEAR), (int((bx0 + bx1 - w) / 2), int(by1 - h)))
    return np.asarray(out) > 127


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ttf", type=Path)
    ap.add_argument("composed", type=Path)
    ap.add_argument("--name", default=None)
    args = ap.parse_args()
    name = args.name or args.ttf.stem
    run = ROOT / f"ml/runs/handwriting/verify_{name}"

    c = ss.collect(args.ttf)
    slots = ss.slot_table()
    user = rc.UserJamo(args.composed, slots)
    at = rc.server.geometry(ss.subset_ttf(args.ttf, c.refs), sorted(c.refs))
    ks = set(ss.dm.ks_x_1001())
    chosen = {r["slot"]: r["chosen"] for r in csv.DictReader(open(run / "selection.csv")) if r["chosen"]}
    pieces = {(slot, ch): piece for slot, cands in c.per_slot.items() for ch, role, ok, piece in cands}

    def final_piece(t, layout):
        """(출처, em 마스크) 사용자가 쓴 것 먼저, 없으면 AI가 고른 조각."""
        s = slot_name(t, layout)
        if s in user.by_slot:
            return "user", user.mask(s)
        if s in chosen:
            return "ai", rc.piece_on_em(pieces[s, chosen[s]], at)
        return None, None

    singles = [t for t in T_CHARS[1:] if t not in PARTS]
    # 배치마다 홑받침 상자 중앙값, 사용자 겹받침의 너비 비율
    single_box = {}
    for layout in LAYOUTS:
        boxes = [bbox(m) for t in singles for _, m in [final_piece(t, layout)] if m is not None and m.any()]
        single_box[layout] = np.median(np.array(boxes), axis=0)
    ratios = []
    user_halves = collections.defaultdict(list)  # (자모, 'L'|'R') → [마스크]
    for t, parts in PARTS.items():
        for layout in LAYOUTS:
            s = slot_name(t, layout)
            if s not in user.by_slot:
                continue
            m = user.mask(s)
            x0, _, x1, _ = bbox(m)
            sb = single_box[layout]
            ratios.append((x1 - x0) / (sb[2] - sb[0]))
            left, right = split_halves(m)
            user_halves[parts[0], "L"].append(left)
            user_halves[parts[1], "R"].append(right)
    widen = float(np.median(ratios))

    def target_box(layout):
        x0, y0, x1, y1 = single_box[layout]
        cx, w = (x0 + x1) / 2, (x1 - x0) * widen
        return cx - w / 2, y0, cx + w / 2, y1

    def half(j, side):
        for key in ((j, side), (j, "R" if side == "L" else "L")):
            if user_halves.get(key):
                return user_halves[key][0]
        return None

    ocr = so.AuxClf()
    ocr.canvas = 128 * at[3] * E / rc.UPM
    rows, tiles = [], []
    for t, parts in PARTS.items():
        for layout in LAYOUTS:
            s = slot_name(t, layout)
            if s in user.by_slot:
                continue
            box = target_box(layout)
            bx0, by0, bx1, by1 = box
            mid = (bx0 + bx1) / 2
            methods = {}
            a, b = half(parts[0], "L"), half(parts[1], "R")
            if a is not None and b is not None:
                methods["half"] = fit_into(a, (bx0, by0, mid, by1)) | fit_into(b, (mid, by0, bx1, by1))
            (sa, pa), (sb_, pb) = final_piece(parts[0], layout), final_piece(parts[1], layout)
            if pa is not None and pb is not None:
                methods[f"squeeze({sa}+{sb_})"] = fit_into(pa, (bx0, by0, mid, by1)) | fit_into(pb, (mid, by0, bx1, by1))
            for other in LAYOUTS:
                o = slot_name(t, other)
                if other != layout and o in user.by_slot:
                    methods["reuse"] = fit_into(user.mask(o), box)
                    break
            if s in chosen:
                methods["ai"] = rc.piece_on_em(pieces[s, chosen[s]], at)
            tests = rc.test_syllables(s, "T", slots, user, ks, set(slots))
            for method, final in methods.items():
                probs = []
                for ch in tests:
                    ink = final.copy()
                    for r, v in slots[ch].items():
                        if r != "T":
                            ink |= user.mask(v)
                    gray = np.where(ink, 0, 255).astype(np.uint8)
                    syl, _, target = so.alternatives(ch, "T")
                    p = ocr.target_prob(gray, syl, target)
                    probs.append((ch, p))
                    tiles.append((s, method, ch, p, gray))
                rows.append({"slot": s, "method": method, "tests": " ".join(f"{ch}:{p:.2f}" for ch, p in probs),
                             "min_p": min(p for _, p in probs)})

    with open(run / "final_compose.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in rows)

    cell, cols = 80, 12
    sheet = Image.new("RGB", (cols * cell, ((len(tiles) + cols - 1) // cols) * (cell + 14)), "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(str(ss.guide.SOURCE), 10)
    for i, (s, method, ch, p, gray) in enumerate(tiles):
        x, y = (i % cols) * cell, (i // cols) * (cell + 14)
        sheet.paste(Image.fromarray(gray).resize((cell - 4, cell - 4)), (x + 2, y))
        if p < so.OCR_PASS:
            draw.rectangle([x + 1, y, x + cell - 2, y + cell - 3], outline=(220, 0, 0), width=2)
        draw.text((x + 2, y + cell - 3), f"{ch} {method.split('(')[0]} {p:.2f}", font=font, fill=(0, 0, 0))
    sheet.save(run / "final_compose.png")

    by_method = collections.defaultdict(list)
    for r in rows:
        by_method[r["method"].split("(")[0]].append(r)
    slots_all = sorted({r["slot"] for r in rows})
    report = [f"대상 슬롯 {len(slots_all)}개(겹·쌍받침 중 사용자가 직접 안 쓴 것), 겹받침 너비 비율 {widen:.2f}"]
    for m, rs in by_method.items():
        ok = [r for r in rs if r["min_p"] >= so.OCR_PASS]
        report.append(f"  {m:8s} 만든 슬롯 {len(rs)}개, 통과(두 시험 음절 모두 0.5 이상) {len(ok)}개, "
                      f"확률 중앙값 {np.median([r['min_p'] for r in rs]):.2f}")
    best = {}
    for r in rows:
        if r["slot"] not in best or r["min_p"] > best[r["slot"]]["min_p"]:
            best[r["slot"]] = r
    report.append(f"  아무 방법이든 통과: {sum(r['min_p'] >= so.OCR_PASS for r in best.values())}/{len(slots_all)}")
    report.append("  통과 못 한 슬롯: " + ", ".join(s for s, r in best.items() if r["min_p"] < so.OCR_PASS))
    (run / "final_compose_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report), f"\n→ {run}", sep="")


if __name__ == "__main__":
    main()
