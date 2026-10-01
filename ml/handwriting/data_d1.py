"""D1 실제 렌더링 데이터 생성 스크립트
- 대상: maker_split.json의 train 폰트 전체(487종)
- 방식: 폰트마다 40자 부분집합 4개(slot_auxclf_finetune.py의 sample_chars 방식),
        dmfont_try.render로 공개 코드와 동일하게 128x128 uint8 렌더링.
- 라벨: (cho, jung, jong), is_clean=1
- 결과: ml/runs/aux_data/d1_images.npz, ml/runs/aux_data/d1_labels.json
"""
import argparse
import io
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import dmfont_try as dm
import slot_split as ss
from data_augment import augment_image

K = dm.kor
FONTS_DIR = ROOT / "datasets/handwriting_fonts/ttf"
OUT_DIR = ROOT / "ml/runs/aux_data"


def sample_chars(glyphs: list[str], n: int, rng: random.Random) -> list[str]:
    by = {}
    for ch in glyphs:
        for r, i in enumerate(K.decompose(ch)):
            by.setdefault((r, i), []).append(ch)
    keys = list(by)
    return list({rng.choice(by[rng.choice(keys)]) for _ in range(n * 2)})[:n]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--subsets", type=int, default=4)
    parser.add_argument("--chars-per-subset", type=int, default=40)
    parser.add_argument("--seed", type=int, default=20260930)
    parser.add_argument("--augment", action="store_true", help="D4 증강 적용 여부")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)

    split = json.loads((ROOT / "ml/splits/maker_split.json").read_text())
    train_fonts = split["train"]
    print(f"[D1] Train fonts count: {len(train_fonts)}")

    images = []
    labels = []
    skipped = []

    t0 = time.time()
    for idx, s in enumerate(train_fonts):
        path = FONTS_DIR / f"{s.replace('/', '__')}.ttf"
        txt_path = path.with_suffix(".txt")
        if not path.exists() or not txt_path.exists():
            skipped.append({"font": s, "reason": "file not found"})
            continue

        try:
            glyphs = [c for c in txt_path.read_text(encoding="utf-8") if 0xAC00 <= ord(c) <= 0xD7A3]
            if len(glyphs) < 36:
                skipped.append({"font": s, "reason": f"too few glyphs ({len(glyphs)})"})
                continue

            font_chars = set()
            for _ in range(args.subsets):
                sampled = sample_chars(glyphs, args.chars_per_subset, rng)
                font_chars.update(sampled)

            subset_bytes = ss.subset_ttf(path, "".join(font_chars))
            rendered = dm.render(subset_bytes)

            for ch, im in rendered.items():
                if not hasattr(im, "size") or im.size != (128, 128):
                    continue
                arr = np.asarray(im, dtype=np.uint8)
                if args.augment:
                    arr = augment_image(arr, rng=rng)
                cho, jung, jong = K.decompose(ch)
                images.append(arr)
                labels.append({
                    "font": s,
                    "char": ch,
                    "cho": int(cho),
                    "jung": int(jung),
                    "jong": int(jong),
                    "is_clean": 1,
                    "split": "D1",
                })
        except Exception as e:
            skipped.append({"font": s, "reason": str(e)})

        if (idx + 1) % 50 == 0 or (idx + 1) == len(train_fonts):
            print(f"[{idx+1}/{len(train_fonts)}] Generated {len(images)} images so far ({time.time()-t0:.1f}s)")

    images_np = np.stack(images, axis=0)  # uint8, shape: (N, 128, 128)
    np.savez_compressed(OUT_DIR / "d1_images.npz", images=images_np)
    (OUT_DIR / "d1_labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT_DIR / "d1_skipped.json").write_text(json.dumps(skipped, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\n[D1 Complete] Total images: {len(images)}, Skipped fonts: {len(skipped)}")
    print(f"Images shape: {images_np.shape}, dtype: {images_np.dtype}")
    print(f"Elapsed: {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
