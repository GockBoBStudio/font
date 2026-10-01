"""P2: 조각 품질 모델 학습 자료를 만든다(실제 폰트 음절 D1에서, AI 이미지 없이).

D1(실제 렌더링 음절 74,949장, train 폰트만)마다 slot_split의 역할 구역으로 조각을 떼고(`role_masks`+`split`),
「깔끔」(자동판정)한 조각만 좋은 조각으로 쓴다. 실제 폰트는 글자가 깨끗해 이 판정이 대체로 맞다(AI 이미지와 다르다).
학습 때 마스크를 고쳐 나쁜 조각을 만든다(pq_train.py). 결과는 비트로 묶어 저장한다.

실행: python ml/handwriting/pq_build_train.py [--limit N]
결과: ml/runs/piece_quality/train/pieces_{clean}.npz — 음절 색인(d1 번호), 역할, 자모 번호, 조각(packbits), 폰트
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "scripts"))
import slot_split as ss  # noqa: E402

AUX = ROOT / "ml/runs/aux_data"
OUT = ROOT / "ml/runs/piece_quality/train"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    labels = json.loads((AUX / "d1_labels.json").read_text(encoding="utf-8"))
    images = np.load(AUX / "d1_images.npz")["images"]
    n = args.limit or len(labels)
    chars = sorted({lab["char"] for lab in labels[:n]})
    t0 = time.time()
    regions = ss.noto_regions(chars)
    print(f"역할 구역 {len(regions)}/{len(chars)}자 ({time.time() - t0:.0f}s)", flush=True)

    rec = {"src": [], "role": [], "jamo": [], "clean": [], "bits": []}
    skipped = {"no_region": 0, "no_ink": 0}
    for i in range(n):
        lab = labels[i]
        reg = regions.get(lab["char"])
        if reg is None:
            skipped["no_region"] += 1
            continue
        img = images[i]
        masks = ss.role_masks(*reg, img)
        if masks is None:
            skipped["no_ink"] += 1
            continue
        clean, pieces = ss.split(img, masks)
        ids = (lab["cho"], lab["jung"], lab["jong"])
        for r, (ok, piece) in enumerate(zip(clean, pieces)):
            if piece.sum() < ss.MIN_PIXELS:
                continue
            rec["src"].append(i)
            rec["role"].append(r)
            rec["jamo"].append(int(ids[r]))
            rec["clean"].append(bool(ok))
            rec["bits"].append(np.packbits(piece.reshape(-1)))
        if (i + 1) % 5000 == 0:
            print(f"{i + 1}/{n} 조각 {len(rec['src'])} ({time.time() - t0:.0f}s)", flush=True)

    np.savez_compressed(OUT / "pieces.npz", src=np.array(rec["src"], np.int32), role=np.array(rec["role"], np.int8),
                        jamo=np.array(rec["jamo"], np.int16), clean=np.array(rec["clean"], bool),
                        bits=np.stack(rec["bits"]))
    fonts = [lab["font"] for lab in labels[:n]]
    (OUT / "d1_fonts.json").write_text(json.dumps(fonts, ensure_ascii=False), encoding="utf-8")
    c = np.array(rec["clean"])
    print(f"조각 {len(c)}개, 깔끔 {c.sum()}개({c.mean():.0%}), 건너뜀 {skipped}, {time.time() - t0:.0f}s → {OUT}")


if __name__ == "__main__":
    main()
