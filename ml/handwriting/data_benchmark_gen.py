"""DM-Font 음절 생성 속도 벤치마크 (5종 테스트)
D2 데이터 생성을 위해 train 폰트 5종으로 폰트 한 벌(KS X 1001 2,350자) 생성 시간을 측정하고,
200종 전체 생성 시 예상 소요 시간을 계산한다.
"""
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import dmfont_try as dm
import slot_split as ss

FONTS_DIR = ROOT / "datasets/handwriting_fonts/ttf"


def main():
    print(f"Device: {dm.DEVICE}")
    split = json.loads((ROOT / "ml/splits/maker_split.json").read_text())
    chars = json.loads((ROOT / "ml/splits/chars.json").read_text())
    ref_chars = chars["ref"]
    ks = dm.ks_x_1001()
    targets = [c for c in ks if c not in ref_chars]
    print(f"Ref chars: {len(ref_chars)}, Targets to generate: {len(targets)}")

    train_fonts = split["train"]
    # 5종 샘플 (시드 고정)
    rng = random.Random(42)
    sample_fonts = rng.sample(train_fonts, 5)
    print("Testing 5 sample fonts:")
    for f in sample_fonts:
        print(f"  - {f}")

    gen = dm.load_gen()
    times = []

    for i, s in enumerate(sample_fonts):
        ttf_path = FONTS_DIR / f"{s.replace('/', '__')}.ttf"
        t0 = time.time()
        # 1. 36자 렌더링
        ref_ttf = ss.subset_ttf(ttf_path, "".join(ref_chars))
        written = dm.render(ref_ttf)
        t_render = time.time() - t0

        # 2. 음절 생성
        t_gen_start = time.time()
        out = dm.generate(gen, written, targets, batch=128)
        t_gen = time.time() - t_gen_start
        t_total = time.time() - t0
        times.append(t_total)
        print(f"[{i+1}/5] {s}: total {t_total:.2f}s (render: {t_render:.2f}s, gen {len(out)} chars: {t_gen:.2f}s)")

    avg_time = np.mean(times)
    est_200 = (avg_time * 200) / 3600
    print("\n--- Summary ---")
    print(f"5 fonts total time: {sum(times):.2f}s, avg per font: {avg_time:.2f}s")
    print(f"Estimated time for 200 fonts: {est_200:.2f} hours ({(avg_time * 200) / 60:.1f} minutes)")


if __name__ == "__main__":
    main()
