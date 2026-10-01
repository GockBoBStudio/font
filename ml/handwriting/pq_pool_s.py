"""빼기 조각(참조 ㅇ 음절 빼기)을 사람이 라벨할 표본(S)을 뽑는다. pq_labeler.py가 읽는 형식(v1_items와 같음).

시험 B(pq_subtract.py ai)의 붙은 초성 1,039개에서, 빼기 조각의 정답 F1 구간(낮음<0.5, 중간 0.5~0.75, 높음≥0.75)이 섞이게
뽑는다: 사람 라벨이 F1과 얼마나 맞는지 보려면 세 구간이 다 있어야 한다. F1은 라벨러 화면에 나오지 않는다.
빨강 = 빼기 조각. 조각이 비어 있으면 뽑지 않는다.

실행: python ml/handwriting/pq_pool_s.py [--total 300]
      python ml/handwriting/pq_labeler.py s      → labeler_s.html (내려받는 파일 labels_s.json)
"""
import argparse
import collections
import json
import random
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SUB = ROOT / "ml/runs/piece_quality/subtract"
OUT = ROOT / "ml/runs/piece_quality/v1"
BANDS = {"low": (0.0, 0.5), "mid": (0.5, 0.75), "high": (0.75, 1.01)}
SHARE = {"low": 0.25, "mid": 0.35, "high": 0.40}  # 낮음이 3%뿐이라 일부러 많이 뽑는다(라벨이 모자라 보이지 않게)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--total", type=int, default=300)
    ap.add_argument("--seed", type=int, default=20261002)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    rows = json.loads((SUB / "ai_rows.json").read_text(encoding="utf-8"))
    z = np.load(SUB / "ai_sheet_imgs.npz")
    chosen = []
    for band, (lo, hi) in BANDS.items():
        idx = [i for i, r in enumerate(rows) if lo <= r["f1_sub"] < hi and z["sub"][i].any()]
        rng.shuffle(idx)
        # 폰트 하나에 쏠리지 않게 폰트당 상한
        cap, per_font, pick = max(3, int(args.total * SHARE[band] / 8)), collections.Counter(), []
        for i in idx:
            if per_font[rows[i]["font"]] < cap:
                per_font[rows[i]["font"]] += 1
                pick.append(i)
            if len(pick) >= int(args.total * SHARE[band]):
                break
        print(f"{band:5s} 풀 {len(idx):4d} → {len(pick)}")
        chosen += [(band, i) for i in pick]
    rng.shuffle(chosen)
    items = [{"id": f"s-{k:04d}", "set": "s", "font": rows[i]["font"], "char": rows[i]["char"], "role": "L",
              "slot": f"초성 {rows[i]['cho']}", "auto_clean": False, "band": band, "f1_sub": rows[i]["f1_sub"],
              "f1_rule": rows[i]["f1_rule"], "row": i} for k, (band, i) in enumerate(chosen)]
    np.savez_compressed(OUT / "s_items.npz", syllables=np.stack([z["syl"][it["row"]] for it in items]),
                        pieces=np.stack([z["sub"][it["row"]] for it in items]))
    (OUT / "s_items.json").write_text(json.dumps({"items": items, "skipped": [], "pool": len(rows)},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"표본 {len(items)}개, 폰트 {len({it['font'] for it in items})}종 → {OUT / 's_items.json'}")


if __name__ == "__main__":
    main()
