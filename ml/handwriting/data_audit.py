"""검수용 개수·중복 해시·접촉 시트, 그리고 눈 라벨용 300장(자동 점수 없이)."""
import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path("/Users/5gockbob/dev/font")
OUT = ROOT / "ml/runs/aux_data"
CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"
ROLE = {"L": "초성", "V": "중성", "T": "종성"}
FONT = ImageFont.truetype("/Users/5gockbob/dev/font/experiments/composition-level/fonts/NotoSansKR-Static400.ttf", 16)


def jamo_name(role: str, jid: int) -> str:
    table = {"L": CHO, "V": JUNG, "T": JONG}[role]
    ch = table[jid]
    return f"{ROLE[role]} {ch if ch != ' ' else '없음'}"


def dup_count(images: np.ndarray) -> int:
    seen = set()
    extra = 0
    for i in range(len(images)):
        h = hashlib.blake2s(images[i].tobytes()).digest()
        if h in seen:
            extra += 1
        else:
            seen.add(h)
    return extra


def class_counts(labels, mode: str) -> dict:
    """mode syllable: cho/jung/jong on the syllable. mode piece: target jamo."""
    if mode == "syllable":
        return {
            "cho": dict(Counter(int(l["cho"]) for l in labels)),
            "jung": dict(Counter(int(l["jung"]) for l in labels)),
            "jong": dict(Counter(int(l["jong"]) for l in labels)),
        }
    by = {"L": Counter(), "V": Counter(), "T": Counter()}
    for l in labels:
        by[l["role"]][int(l["target_jamo_id"])] += 1
    return {role: dict(by[role]) for role in by}


def sheet(path: Path, images: list[np.ndarray], captions: list[str], cols: int = 4):
    cell, cap_h = 128, 28
    rows = (len(images) + cols - 1) // cols
    canvas = Image.new("RGB", (cols * cell, rows * (cell + cap_h)), "white")
    draw = ImageDraw.Draw(canvas)
    for i, (im, cap) in enumerate(zip(images, captions)):
        x, y = (i % cols) * cell, (i // cols) * (cell + cap_h)
        canvas.paste(Image.fromarray(im).convert("RGB"), (x, y))
        draw.text((x + 2, y + cell + 2), cap[:22], fill=(0, 0, 0), font=FONT)
    canvas.save(path)


def main():
    report = {}
    # D1 D2 hashes and class counts. Load one at a time.
    for name, mode in (("d1", "syllable"), ("d2", "syllable")):
        images = np.load(OUT / f"{name}_images.npz")["images"]
        labels = json.loads((OUT / f"{name}_labels.json").read_text())
        report[name] = {
            "n": len(labels),
            "dup_extra": dup_count(images),
            "fonts": dict(Counter(l["font"] for l in labels)),
            "classes": class_counts(labels, mode),
            "class_nunique": {
                "cho": len({int(l["cho"]) for l in labels}),
                "jung": len({int(l["jung"]) for l in labels}),
                "jong": len({int(l["jong"]) for l in labels}),
            },
        }
        rng = random.Random(0)
        pick = rng.sample(range(len(labels)), 16)
        sheet(OUT / f"sheet_{name}.png", [images[i] for i in pick], [f"{labels[i]['font'].split('/')[-1]} {labels[i]['char']}" for i in pick])
        del images
        print(name, report[name]["n"], "dups", report[name]["dup_extra"], "classes", report[name]["class_nunique"])

    d3 = json.loads((OUT / "d3_all_pieces_labels.json").read_text())
    d3_imgs = np.load(OUT / "d3_all_pieces_images.npz")["images"]
    report["d3"] = {
        "n": len(d3),
        "dup_extra": dup_count(d3_imgs),
        "kinds": dict(Counter(l["label_kind"] for l in d3)),
        "fonts": dict(Counter(l["font"] for l in d3)),
        "classes": class_counts(d3, "piece"),
    }
    rng = random.Random(1)
    for kind, fname in (("heuristic_clean", "sheet_d3_clean.png"), ("broken_by_construction", "sheet_d3_broken.png")):
        pool = [i for i, l in enumerate(d3) if l["label_kind"] == kind]
        pick = rng.sample(pool, 16)
        sheet(OUT / fname, [d3_imgs[i] for i in pick], [f"{d3[i]['role']}{d3[i]['target_jamo_id']} {d3[i]['char']}" for i in pick])
    del d3_imgs
    print("d3", report["d3"]["n"], report["d3"]["kinds"], "dups", report["d3"]["dup_extra"])

    e1 = json.loads((OUT / "e1_labels.json").read_text())
    e1_imgs = np.load(OUT / "e1_images.npz")["images"]
    syl = np.load(OUT / "e1_syllables.npz")["images"]
    report["e1"] = {
        "n": len(e1),
        "syllables": int(np.load(OUT / "e1_syllables.npz")["images"].shape[0]) if False else len(syl),
        "dup_extra": dup_count(e1_imgs),
        "broken": sum(l["auto_label"] == "broken" for l in e1),
        "fonts": dict(Counter(l["font"] for l in e1)),
        "by_role": {},
        "classes": class_counts(e1, "piece"),
    }
    for role in "LVT":
        rows = [l for l in e1 if l["role"] == role]
        report["e1"]["by_role"][role] = {"n": len(rows), "broken": sum(l["auto_label"] == "broken" for l in rows), "jamo_nunique": len({l["target_jamo_id"] for l in rows})}
    rng = random.Random(2)
    for kind, fname in (("clean", "sheet_e1_clean.png"), ("broken", "sheet_e1_broken.png")):
        pool = [i for i, l in enumerate(e1) if l["auto_label"] == kind]
        pick = rng.sample(pool, 16)
        sheet(OUT / fname, [e1_imgs[i] for i in pick], [jamo_name(e1[i]["role"], e1[i]["target_jamo_id"]) for i in pick])

    # 눈 라벨 300. 자동 라벨은 고를 때만 쓰고 그림에는 안 적는다.
    by = defaultdict(lambda: {"broken": [], "clean": []})
    for i, lab in enumerate(e1):
        by[(lab["role"], int(lab["target_jamo_id"]))][lab["auto_label"]].append(i)
    keys = sorted(by)
    broken_pick = []
    while len(broken_pick) < 100:
        moved = False
        for k in keys:
            if by[k]["broken"]:
                broken_pick.append(by[k]["broken"].pop())
                moved = True
                if len(broken_pick) >= 100:
                    break
        if not moved:
            break
    rest = []
    while len(broken_pick) + len(rest) < 300:
        moved = False
        for k in keys:
            took = False
            for kind in ("clean", "broken"):
                if by[k][kind]:
                    rest.append(by[k][kind].pop())
                    took = True
                    break
            moved = moved or took
            if len(broken_pick) + len(rest) >= 300:
                break
        if not moved:
            break
    chosen = broken_pick + rest
    random.Random(20260930).shuffle(chosen)
    vis_dir = OUT / "visual_pages"
    vis_dir.mkdir(exist_ok=True)
    index = []
    page_n = 12
    for p0 in range(0, len(chosen), page_n):
        chunk = chosen[p0:p0 + page_n]
        w, h = 128 * 2 + 160, 128
        canvas = Image.new("RGB", (w, h * len(chunk)), "white")
        draw = ImageDraw.Draw(canvas)
        for row, i in enumerate(chunk):
            lab = e1[i]
            y = row * h
            canvas.paste(Image.fromarray(e1_imgs[i]).convert("RGB"), (0, y))
            canvas.paste(Image.fromarray(syl[lab["source_index"]]).convert("RGB"), (128, y))
            name = jamo_name(lab["role"], int(lab["target_jamo_id"]))
            draw.text((260, y + 40), f"id {i}", fill=(0, 0, 0), font=FONT)
            draw.text((260, y + 60), name, fill=(0, 0, 0), font=FONT)
            draw.text((260, y + 80), lab["char"], fill=(0, 0, 0), font=FONT)
            index.append({"id": i, "jamo": name, "char": lab["char"], "page": p0 // page_n})
        canvas.save(vis_dir / f"page_{p0 // page_n:02d}.png")
    (OUT / "visual_index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print("visual", len(index), "pages", (len(index) + page_n - 1) // page_n)

    # E2 crops from the existing review sheet. Column 1 is the piece, column 2 the syllable.
    slots = [r["slot"] for r in csv.DictReader(open(ROOT / "ml/runs/handwriting/slots_mine/slots.csv", encoding="utf-8"))]
    reps = {r["slot"] for r in csv.DictReader(open(ROOT / "ml/runs/handwriting/verify_mine/scores.csv", encoding="utf-8")) if r["representative"] == "True"}
    review = Image.open(ROOT / "ml/runs/handwriting/verify_mine/review.png")
    cell, cols = 64, 6
    e2_dir = OUT / "e2_pages"
    e2_dir.mkdir(exist_ok=True)
    e2 = []
    for i, slot in enumerate(slots):
        if slot not in reps:
            continue
        x = (i % cols) * cell * 3
        y = (i // cols) * (cell + 14)
        piece = review.crop((x + cell + 2, y, x + cell + 2 + cell - 4, y + cell - 4)).resize((128, 128), Image.NEAREST)
        syll = review.crop((x + 2 * cell + 2, y, x + 2 * cell + 2 + cell - 4, y + cell - 4)).resize((128, 128), Image.NEAREST)
        e2.append((slot, piece, syll))
    page_n = 10
    for p0 in range(0, len(e2), page_n):
        chunk = e2[p0:p0 + page_n]
        canvas = Image.new("RGB", (128 * 2 + 220, 128 * len(chunk)), "white")
        draw = ImageDraw.Draw(canvas)
        for row, (slot, piece, syll) in enumerate(chunk):
            y = row * 128
            canvas.paste(piece.convert("RGB"), (0, y))
            canvas.paste(syll.convert("RGB"), (128, y))
            draw.text((270, y + 50), slot, fill=(0, 0, 0), font=FONT)
        canvas.save(e2_dir / f"page_{p0 // page_n:02d}.png")
    (OUT / "e2_index.json").write_text(json.dumps([s for s, _, _ in e2], ensure_ascii=False, indent=1), encoding="utf-8")
    print("e2", len(e2))

    # class coverage holes
    def holes(counts, n, label):
        missing = [i for i in range(n) if counts.get(i, counts.get(str(i), 0)) == 0]
        return missing
    for name in ("d1", "d2"):
        c = report[name]["classes"]
        report[name]["missing"] = {
            "cho": holes(c["cho"], 19, "cho"),
            "jung": holes(c["jung"], 21, "jung"),
            "jong": holes(c["jong"], 28, "jong"),
        }
    (OUT / "audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("audit written")


if __name__ == "__main__":
    main()
