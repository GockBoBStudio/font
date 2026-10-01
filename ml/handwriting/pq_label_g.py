"""G 라벨(labels_g.json) 집계: 못 본 폰트의 라벨 분포(역할별), 중앙값 선택 vs 무작위 선택의 정상 비율, 슬롯별 정상 후보 유무.

실행: python ml/handwriting/pq_label_g.py
"""
import collections
import json
from pathlib import Path

import numpy as np

V = Path(__file__).resolve().parents[2] / "ml/runs/piece_quality/v1"


def rate(xs):
    return f"{np.mean(xs):.0%} ({int(np.sum(xs))}/{len(xs)})" if len(xs) else "-"


def main() -> None:
    lab = {i["id"]: i["label"] for i in json.loads((V / "labels_g.json").read_text(encoding="utf-8"))}
    meta = json.loads((V / "g_items.json").read_text(encoding="utf-8"))["items"]
    rows = [{**m, "label": lab[m["id"]]} for m in meta if m["id"] in lab]
    print(f"라벨 {len(lab)}개 / 표본 {len(meta)}개, 표본에 없는 라벨 {len(set(lab) - {m['id'] for m in meta})}개")
    print("전체:", dict(collections.Counter(r["label"] for r in rows)))
    for role in "LVT":
        c = collections.Counter(r["label"] for r in rows if r["role"] == role)
        n = sum(c.values())
        print(f"  역할 {role}: n={n} " + " ".join(f"{k} {v}" for k, v in c.most_common()))
    ok = lambda r: r["label"] == "정상"
    gen = lambda r: r["label"] == "생성 오류"
    seg = lambda r: r["label"] == "분할 오류"
    print(f"\n정상 {rate([ok(r) for r in rows])}, 생성 오류 {rate([gen(r) for r in rows])}, 분할 오류 {rate([seg(r) for r in rows])}")
    med = [r for r in rows if r["is_medoid"]]
    rnd = [r for r in rows if not r["is_medoid"]]
    print(f"\n[중앙값 선택] 정상 {rate([ok(r) for r in med])}, 생성 오류 {rate([gen(r) for r in med])}, 분할 오류 {rate([seg(r) for r in med])}")
    print(f"[무작위 후보] 정상 {rate([ok(r) for r in rnd])}, 생성 오류 {rate([gen(r) for r in rnd])}, 분할 오류 {rate([seg(r) for r in rnd])}")
    print(f"[규칙 깔끔] 정상 {rate([ok(r) for r in rows if r['auto_clean']])} / [규칙 깔끔 아님] 정상 "
          f"{rate([ok(r) for r in rows if not r['auto_clean']])}")
    by = collections.defaultdict(list)
    for r in rows:
        by[r["slot"]].append(r)
    both = sum(1 for v in by.values() if any(ok(x) for x in v))
    print(f"\n슬롯 {len(by)}개 중 정상 후보가 하나라도 있는 슬롯 {both}개, 중앙값이 정상인 슬롯 "
          f"{sum(1 for v in by.values() if any(x['is_medoid'] and ok(x) for x in v))}개")
    print("슬롯별(정상 수/후보 수, 중앙값 정상 여부):")
    for s, v in sorted(by.items(), key=lambda kv: np.mean([ok(x) for x in kv[1]])):
        m = next((x for x in v if x["is_medoid"]), None)
        print(f"  {s:24s} {sum(ok(x) for x in v)}/{len(v)} 중앙값 {'정상' if m and ok(m) else (m['label'] if m else '-')}")
    f = collections.defaultdict(list)
    for r in rows:
        f[r["font"]].append(ok(r))
    print("\n폰트별 정상률(n≥6):", {k: rate(v) for k, v in sorted(f.items()) if len(v) >= 6})
    bad = [r for r in rows if not ok(r)]
    print(f"\n오류 {len(bad)}개가 있는 폰트(오류/표본):", {k: f"{sum(not x for x in v)}/{len(v)}" for k, v in f.items() if not all(v)})
    print("오류 (폰트, 슬롯):", dict(collections.Counter((r["font"], r["slot"]) for r in bad)))
    clean_fonts = [r for r in rows if all(f[r["font"]])]
    print(f"오류가 한 번도 없는 폰트 {sum(all(v) for v in f.values())}/{len(f)}종")
    mixed = {s: v for s, v in by.items() if 0 < sum(ok(x) for x in v) < len(v)}
    print(f"같은 슬롯 안에서 정상과 오류가 섞인 슬롯 {len(mixed)}개(후보를 골라서 피할 수 있는 경우):",
          {s: f"{sum(ok(x) for x in v)}/{len(v)}" for s, v in mixed.items()})


if __name__ == "__main__":
    main()
