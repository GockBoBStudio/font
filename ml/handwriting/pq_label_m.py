"""모델 조각 라벨(labels_m.json) 집계: 라벨 분포, 역할·슬롯별, 조각 크기별, (있으면) 같은 음절의 빼기 조각 라벨(labels_s.json)과 짝지은 비교.

실행: python ml/handwriting/pq_label_m.py
"""
import collections
import json
from pathlib import Path

import numpy as np

V = Path(__file__).resolve().parents[2] / "ml/runs/piece_quality/v1"


def main() -> None:
    lab = {i["id"]: i["label"] for i in json.loads((V / "labels_m.json").read_text(encoding="utf-8"))}
    meta = json.loads((V / "m_items.json").read_text(encoding="utf-8"))["items"]
    z = np.load(V / "m_items.npz")
    n = len(meta)
    print(f"라벨 {len(lab)}개 / 표본 {n}개, 표본에 없는 라벨 {len(set(lab) - {m['id'] for m in meta})}개")
    cnt = collections.Counter(lab.values())
    for k, v in cnt.most_common():
        print(f"  {k:8s} {v:4d} ({v / len(lab):.0%})")
    rows = []
    for i, m in enumerate(meta):
        if m["id"] not in lab:
            continue
        ink = int((z["syllables"][i] < 128).sum())
        rows.append({"id": m["id"], "s_id": m["s_id"], "label": lab[m["id"]], "slot": m["slot"],
                     "share": int(z["pieces"][i].sum()) / max(ink, 1), "font": m["font"]})
    ok = [r["label"] == "정상" for r in rows]
    print(f"\n정상 비율 {np.mean(ok):.1%} (95% 구간 약 ±{1.96 * np.sqrt(np.mean(ok) * (1 - np.mean(ok)) / len(ok)):.1%})")
    print("초성 자모별 정상률(표본 5개 이상):")
    by = collections.defaultdict(list)
    for r in rows:
        by[r["slot"]].append(r["label"] == "정상")
    for s, v in sorted(by.items(), key=lambda kv: np.mean(kv[1])):
        if len(v) >= 5:
            print(f"  {s:8s} n={len(v):3d} 정상 {np.mean(v):.0%}")
    sh = np.array([r["share"] for r in rows])
    print("조각/음절 잉크 비율 구간별 정상률:", {f"{lo:.1f}~{hi:.1f}": f"{np.mean([o for o, s in zip(ok, sh) if lo <= s < hi]):.0%}"
                                      f"(n={sum(1 for s in sh if lo <= s < hi)})"
                                      for lo, hi in ((0, .15), (.15, .3), (.3, .5), (.5, 1.01)) if any(lo <= s < hi for s in sh)})
    f = collections.defaultdict(list)
    for r in rows:
        f[r["font"]].append(r["label"] == "정상")
    print("폰트별 정상률(5개 이상):", {k: f"{np.mean(v):.0%}(n={len(v)})" for k, v in sorted(f.items()) if len(v) >= 5})
    sp = V / "labels_s.json"
    if sp.exists():
        ls = {i["id"]: i["label"] for i in json.loads(sp.read_text(encoding="utf-8"))}
        pair = [(r["label"], ls[r["s_id"]]) for r in rows if r["s_id"] in ls]
        print(f"\n같은 음절의 빼기 조각 라벨 {len(pair)}쌍: 빼기 정상 {np.mean([b == '정상' for _, b in pair]):.0%} / 모델 정상 "
              f"{np.mean([a == '정상' for a, _ in pair]):.0%}")
        print("  (모델, 빼기) 조합:", dict(collections.Counter(pair)))
    else:
        print("\nlabels_s.json 없음: 빼기 조각과의 짝 비교는 건너뜀")


if __name__ == "__main__":
    main()
