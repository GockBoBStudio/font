"""1단계 점검: 후보 1개 슬롯이 구조적인가, k=10/5가 전체 후보와 얼마나 다른가, 굵힌 점수·비율 점수의 분포.

실행: python ml/handwriting/pq_slot_check1.py
"""
import collections
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_slot_lib as lib  # noqa: E402

T = json.loads((lib.DATA / "table.json").read_text(encoding="utf-8"))


def main() -> None:
    u = T["user/ai36"]
    few = {s: r for s, r in u.items() if r["n"] < 2}
    print(f"[후보 2개 미만 슬롯] 사용자 폰트 {len(few)}개: 후보 0개 {sum(r['n'] == 0 for r in few.values())}, 1개 {sum(r['n'] == 1 for r in few.values())}")
    st = collections.Counter(r["structural"] for r in few.values())
    print("  이 슬롯을 갖는 음절 수(structural) 분포:", dict(sorted(st.items())))
    print("  후보가 모자란 슬롯의 종류:", dict(collections.Counter(s.split("(")[0].split()[0] for s in few)))
    for s, r in list(few.items())[:6]:
        print(f"   {s:30s} n={r['n']} structural={r['structural']}")
    same = sum(1 for f in T for s, r in T[f].items() if r["n"] < 2 and (T["user/ai36"][s]["n"] < 2))
    print(f"  29개 폰트 전체에서 후보 2개 미만인 슬롯 수 평균 {np.mean([sum(r['n'] < 2 for r in T[f].values()) for f in T]):.1f}개, "
          f"폰트마다 같은 슬롯인가: {len({tuple(sorted(s for s, r in T[f].items() if r['n'] < 2)) for f in T})}종류")
    sib = [r["sib"] for f in T for r in T[f].values() if r["sib"] is not None]
    print(f"  슬롯 간 일치도(sib)가 계산된 슬롯 {len(sib)}개, 중앙 {np.median(sib):.2f}")

    print("\n[k에 따른 변화] 못 본 폰트 슬롯의 k10/k5와 전체 후보 일치도(raw) 상관과 평균 차이")
    for tag in ("k10", "k5"):
        a = [(r[f"{tag}_raw"], r["all_raw"]) for f in T for r in T[f].values() if r[f"{tag}_raw"] is not None and r["all_raw"] is not None]
        x, y = np.array(a).T
        print(f"  {tag} vs 전체: 상관 {np.corrcoef(x, y)[0, 1]:.3f}, 평균 차이 {np.mean(x - y):+.3f}, 절대 차이 중앙 {np.median(np.abs(x - y)):.3f}")
    print("\n[구간별 슬롯 수(못 본 폰트, k=10 raw)]")
    seen = [f for f in T if f != "user/ai36"]
    v = np.array([r["k10_raw"] for f in seen for r in T[f].values() if r["k10_raw"] is not None])
    for lo, hi in ((0, .3), (.3, .45), (.45, .6), (.6, 9)):
        print(f"  {lo}~{hi}: {int(((v >= lo) & (v < hi)).sum())}개")
    d = np.array([r["k10_dil"] for f in seen for r in T[f].values() if r["k10_dil"] is not None])
    print(f"  굵힌(dil) 점수 분위수 5/25/50/75: {np.percentile(d, [5, 25, 50, 75]).round(2)} (raw {np.percentile(v, [5, 25, 50, 75]).round(2)})")
    k = [(f, np.median([r["k10_raw"] for r in T[f].values() if r["k10_raw"] is not None])) for f in seen]
    print("  폰트 일치도 중앙값이 낮은 5종:", [(f, round(x, 2)) for f, x in sorted(k, key=lambda t: t[1])[:5]])
    k5 = [r["k5_raw"] for f in seen for r in T[f].values() if r["k5_raw"] is not None]
    print(f"  k=5에서 0.45 미만 슬롯 비율 {np.mean(np.array(k5) < .45):.1%} (k=10 {np.mean(v < .45):.1%})")


if __name__ == "__main__":
    main()
