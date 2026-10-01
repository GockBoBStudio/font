"""라벨 기준 점검: 라벨별로 조각이 음절 잉크에서 차지하는 비율과 자동 판정(깔끔)의 분포를 본다.

「생성 오류」인데 조각이 음절 잉크의 대부분이면 실제로는 분할 오류(조각이 다른 자모까지 삼킴)일 가능성이 크다.
실행: python ml/handwriting/pq_label_check.py
"""
import collections
import json
from pathlib import Path

import numpy as np

V = Path(__file__).resolve().parents[2] / "ml/runs/piece_quality/v1"


def main() -> None:
    lab = {i["id"]: i["label"] for i in json.loads((V / "labels.json").read_text(encoding="utf-8"))}
    rows = []
    for w in ("v1", "v2"):
        meta = json.loads((V / f"{w}_items.json").read_text(encoding="utf-8"))["items"]
        z = np.load(V / f"{w}_items.npz")
        for i, it in enumerate(meta):
            ink = int((z["syllables"][i] < 128).sum())
            share = int(z["pieces"][i].sum()) / max(ink, 1)
            rows.append((lab[it["id"]], it["role"], bool(it["auto_clean"]), share, it["set"]))
    for label in ("정상", "생성 오류", "분할 오류", "판정 불가"):
        r = [x for x in rows if x[0] == label]
        if not r:
            continue
        sh = np.array([x[3] for x in r])
        big = float((sh >= 0.8).mean())
        print(f"{label:6s} n={len(r):3d} 조각/음절 잉크 비율 중앙 {np.median(sh):.2f} (≥0.8 = 음절 거의 전체 {big:.0%}) "
              f"자동 깔끔 {sum(x[2] for x in r)}개")
    print("\n생성 오류 중 조각이 음절 잉크의 80% 이상(=사실상 분할 오류 후보):",
          sum(1 for x in rows if x[0] == "생성 오류" and x[3] >= 0.8), "/", sum(1 for x in rows if x[0] == "생성 오류"))
    print("생성 오류 중 자동 깔끔:", sum(1 for x in rows if x[0] == "생성 오류" and x[2]),
          " 그 조각 비율 중앙 %.2f" % np.median([x[3] for x in rows if x[0] == "생성 오류" and x[2]]))
    print("역할별 정상률:", {r: f"{np.mean([x[0] == '정상' for x in rows if x[1] == r]):.0%}" for r in "LVT"})


if __name__ == "__main__":
    main()
