"""정정 C·D. D1 중복 제거, 솔뫼 김대건체 재시도, noonnu/777을 D2/D3에 합침, 평가 분할을 저장한다.

증강 여부는 저장 이미지를 다시 렌더·생성해 바이트가 같은지로 확인한다.
"""
import csv
import hashlib
import json
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import dmfont_try as dm
import slot_split as ss
import data_d1
import data_d2_d3 as d23

OUT = ROOT / "ml/runs/aux_data"
FONTS = ROOT / "datasets/handwriting_fonts/ttf"
GONGU_DROP = [
    "manual/gongu/KCC안중근체",
    "manual/gongu/60. 영양군 음식디미방체 (KOGL 1유형)",
    "manual/gongu/김정철_손글씨체",
    "manual/gongu/78.막걸리체(KOGL 1유형)",
    "manual/gongu/88.행복고흥체 B(KOGL 1유형)",
    "manual/gongu/도봉옛길체",
]


def blake(im: np.ndarray) -> bytes:
    return hashlib.blake2s(im.tobytes()).digest()


def check_d1_augment(images, labels) -> bool:
    font = labels[0]["font"]
    chars = []
    idxs = []
    for i, lab in enumerate(labels):
        if lab["font"] != font:
            break
        chars.append(lab["char"])
        idxs.append(i)
    path = FONTS / f"{font.replace('/', '__')}.ttf"
    rendered = dm.render(ss.subset_ttf(path, "".join(chars)))
    same = 0
    for i, ch in zip(idxs, chars):
        im = rendered.get(ch)
        if isinstance(im, Image.Image) and np.array_equal(np.asarray(im, np.uint8), images[i]):
            same += 1
    print(f"d1 augment check {font}: {same}/{len(chars)} identical")
    return same == len(chars)


def check_d2_augment(images, labels) -> bool:
    lab = labels[0]
    ref = "".join(json.loads((ROOT / "ml/splits/chars.json").read_text())["ref"])
    path = FONTS / f"{lab['font'].replace('/', '__')}.ttf"
    written = {ch: im for ch, im in dm.render(ss.subset_ttf(path, ref)).items() if isinstance(im, Image.Image)}
    gen = dm.load_gen()
    out = dm.generate(gen, written, [lab["char"]], batch=1)
    im = out.get(lab["char"])
    diff = np.abs(np.asarray(im, np.int16) - images[0].astype(np.int16))
    ok = isinstance(im, Image.Image) and int(diff.max()) <= 1
    print(f"d2 augment check {lab['font']} {lab['char']}: max_diff={int(diff.max())} identical_within_1={ok}")
    return ok


def add_solmoe(images, labels):
    font = "manual/gongu/솔뫼 김대건체(OFL)"
    path = FONTS / f"{font.replace('/', '__')}.ttf"
    glyphs = [c for c in path.with_suffix(".txt").read_text(encoding="utf-8") if 0xAC00 <= ord(c) <= 0xD7A3]
    rng = random.Random(20260930)
    picked = set()
    for _ in range(4):
        picked.update(data_d1.sample_chars(glyphs, 40, rng))
    rendered = dm.render(ss.subset_ttf(path, "".join(picked)))
    added, errors = [], []
    for ch, im in rendered.items():
        if not isinstance(im, Image.Image):
            errors.append({"font": font, "char": ch, "reason": "render returned non-image"})
            continue
        arr = np.asarray(im, np.uint8)
        cho, jung, jong = dm.kor.decompose(ch)
        images.append(arr)
        labels.append({
            "font": font, "char": ch, "cho": int(cho), "jung": int(jung), "jong": int(jong),
            "is_clean": 1, "split": "D1",
        })
        added.append(ch)
    print(f"solmoe added {len(added)} errors {len(errors)}")
    return errors


def dedup(images, labels):
    seen = {}
    keep_i, dropped = [], []
    for i, im in enumerate(images):
        h = blake(im)
        if h in seen:
            dropped.append({"font": labels[i]["font"], "char": labels[i]["char"], "dup_of_index": seen[h]})
            continue
        seen[h] = i
        keep_i.append(i)
    images = [images[i] for i in keep_i]
    labels = [labels[i] for i in keep_i]
    print(f"d1 dedup dropped {len(dropped)} kept {len(images)}")
    return images, labels, dropped


def merge_777(d2_imgs, d2_labs):
    extra_i = np.load(OUT / "noonnu777_d2.npz")["images"]
    extra_l = json.loads((OUT / "noonnu777_d2_labels.json").read_text())
    # 멱등: 이미 합쳤으면 다시 붙이지 않는다(재실행하면 같은 폰트가 두 번 들어가 source_index가 어긋난다).
    if any(lab["font"] == "noonnu/777" for lab in d2_labs):
        print("noonnu/777 already merged, skip")
        return len(extra_l), {"heuristic_clean": 0, "heuristic_fail": 0, "broken_by_construction": 0}
    base = len(d2_imgs)
    d2_imgs.extend(list(extra_i))
    d2_labs.extend(extra_l)
    pieces = json.loads((OUT / "noonnu777_d3_labels.json").read_text())
    piece_i = np.load(OUT / "noonnu777_d3.npz")["images"] if pieces else np.zeros((0, 128, 128), np.uint8)
    for lab in pieces:
        lab["source_index"] += base
    groups = {
        "heuristic_clean": [],
        "heuristic_fail": [],
        "broken_by_construction": [],
    }
    for im, lab in zip(piece_i, pieces):
        groups[lab["label_kind"]].append((im, lab))

    def extend(name, pairs):
        if not pairs:
            return
        imgs = np.load(OUT / f"{name}_images.npz")["images"]
        labs = json.loads((OUT / f"{name}_labels.json").read_text())
        add = np.stack([p[0] for p in pairs])
        np.savez_compressed(OUT / f"{name}_images.npz", images=np.concatenate([imgs, add], 0))
        labs.extend(p[1] for p in pairs)
        (OUT / f"{name}_labels.json").write_text(json.dumps(labs, ensure_ascii=False), encoding="utf-8")
        print(name, "->", len(labs))

    extend("d3_clean", groups["heuristic_clean"])
    broken = groups["heuristic_fail"] + groups["broken_by_construction"]
    extend("d3", broken)
    extend("d3_all_pieces", groups["heuristic_clean"] + broken)
    return len(extra_l), {k: len(v) for k, v in groups.items()}


def splits_effective():
    split = json.loads((ROOT / "ml/splits/maker_split.json").read_text())
    man = {}
    with (ROOT / "datasets/handwriting_fonts/manifest.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            man[row["style"]] = row["maker"]
    drop = set(GONGU_DROP)
    train = list(split["train"])
    val = [s for s in split["val"] if s not in drop]
    test = [s for s in split["test"] if s not in drop]
    def makers(ids):
        return {man.get(s, "") for s in ids}
    overlap_font = (set(train) & set(val)) | (set(train) & set(test)) | (set(val) & set(test))
    overlap_maker = (makers(train) & makers(val)) | (makers(train) & makers(test))
    out = {
        "dropped_gongu": GONGU_DROP,
        "train": train,
        "val": val,
        "test": test,
        "counts": {"train": len(train), "val": len(val), "test": len(test)},
        "overlap_font_ids": sorted(overlap_font),
        "overlap_makers": sorted(m for m in overlap_maker if m),
    }
    (OUT / "splits_effective.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("splits", out["counts"], "font overlap", out["overlap_font_ids"], "maker overlap", out["overlap_makers"])
    return out


def main():
    d1 = list(np.load(OUT / "d1_images.npz")["images"])
    d1_labs = json.loads((OUT / "d1_labels.json").read_text())
    d1_aug = check_d1_augment(d1, d1_labs)
    if not d1_aug:
        raise SystemExit("D1 re-render did not match stored images; augmented flag not written")
    if not any(lab["font"] == "manual/gongu/솔뫼 김대건체(OFL)" for lab in d1_labs):
        solmoe_errors = add_solmoe(d1, d1_labs)
    else:
        solmoe_errors = []
        print("solmoe already present")
    d1, d1_labs, dropped_now = dedup(d1, d1_labs)
    dup_path = OUT / "d1_dup_dropped.json"
    if dropped_now:
        dropped = dropped_now
        dup_path.write_text(json.dumps(dropped, ensure_ascii=False), encoding="utf-8")
    else:
        dropped = json.loads(dup_path.read_text()) if dup_path.exists() else []
        print("d1 dup record kept", len(dropped))
    np.savez_compressed(OUT / "d1_images.npz", images=np.stack(d1))
    (OUT / "d1_labels.json").write_text(json.dumps(d1_labs, ensure_ascii=False), encoding="utf-8")
    skipped = [s for s in json.loads((OUT / "d1_skipped.json").read_text()) if s["font"] != "manual/gongu/솔뫼 김대건체(OFL)"]
    skipped.extend(solmoe_errors)
    (OUT / "d1_skipped.json").write_text(json.dumps(skipped, ensure_ascii=False, indent=1), encoding="utf-8")

    d2 = list(np.load(OUT / "d2_images.npz")["images"])
    d2_labs = json.loads((OUT / "d2_labels.json").read_text())
    d2_aug = check_d2_augment(d2, d2_labs)
    if not d2_aug:
        raise SystemExit("D2 regeneration did not match stored images; augmented flag not written")
    n777, pieces777 = merge_777(d2, d2_labs)
    np.savez_compressed(OUT / "d2_images.npz", images=np.stack(d2))
    (OUT / "d2_labels.json").write_text(json.dumps(d2_labs, ensure_ascii=False), encoding="utf-8")

    meta = {
        "d1": {"augmented": not d1_aug, "images": len(d1_labs), "dup_removed": len(dropped), "solmoe_errors": solmoe_errors},
        "d2": {"augmented": not d2_aug, "images": len(d2_labs), "noonnu777_added": n777},
        "d3": {"augmented": False, "noonnu777_pieces": pieces777},
    }
    # identical render => not augmented. Store the boolean the training side reads.
    (OUT / "d1_meta.json").write_text(json.dumps({"augmented": not d1_aug, "images": len(d1_labs), "duplicate_images_removed": len(dropped)}, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "d2_meta.json").write_text(json.dumps({"augmented": not d2_aug, "images": len(d2_labs), "noonnu777_added": n777}, ensure_ascii=False, indent=2), encoding="utf-8")
    d3meta = json.loads((OUT / "d3_meta.json").read_text())
    d3meta["augmented"] = False
    d3meta["noonnu777_pieces"] = pieces777
    (OUT / "d3_meta.json").write_text(json.dumps(d3meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "augment_check.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    splits_effective()
    for name in ("noonnu777_d2.npz", "noonnu777_d2_labels.json", "noonnu777_d3.npz", "noonnu777_d3_labels.json"):
        p = OUT / name
        if p.exists():
            p.unlink()


if __name__ == "__main__":
    main()
