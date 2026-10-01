"""pq_slot_scores.py 결과(summary.json) 요약: 전체 분포, 폰트별 낮은 슬롯 수, 슬롯 종류별 낮은 비율, 후보가 모자란 슬롯.

실행: python ml/handwriting/pq_slot_report.py [임계값=0.45]
"""
import collections
import json
import sys
from pathlib import Path

import numpy as np

S = json.loads((Path(__file__).resolve().parents[2] / "ml/runs/piece_quality/slot_scores/summary.json").read_text(encoding="utf-8"))
T = float(sys.argv[1]) if len(sys.argv) > 1 else 0.45


def main() -> None:
    allv = [(f, s, x["score"]) for f, d in S.items() for s, x in d.items() if x["score"] is not None]
    none = collections.Counter(f for f, d in S.items() for x in d.values() if x["score"] is None)
    v = np.array([a[2] for a in allv])
    print(f"폰트 {len(S)}개, 점수 슬롯 {len(v)}개, 후보 2개 미만이라 점수 없음 {sum(none.values())}개 (폰트당 {np.mean(list(none.values())) if none else 0:.0f}개)")
    print(f"분위수 5/25/50/75: {np.percentile(v, [5, 25, 50, 75]).round(2)}, {T} 미만 {np.mean(v < T):.1%}")
    per = {f: sum(1 for ff, s, x in allv if ff == f and x < T) for f in S}
    heavy = {f: n for f, n in per.items() if n >= 40}
    print(f"\n{T} 미만이 40개 이상인 폰트(폰트 단위 문제로 보임): {heavy}")
    print(f"그 폰트들을 뺀 나머지 {len(S) - len(heavy)}종의 {T} 미만 슬롯: {sum(n for f, n in per.items() if f not in heavy)}개 / "
          f"{sum(1 for f, s, x in allv if f not in heavy)}개 ({sum(n for f, n in per.items() if f not in heavy) / sum(1 for f, s, x in allv if f not in heavy):.1%})")
    rest = [(f, s, x) for f, s, x in allv if f not in heavy]
    by = collections.defaultdict(list)
    for f, s, x in rest:
        by[s.split("(")[0]].append(x)
    print("\n나머지 폰트에서 일치도가 낮은 슬롯(자모 단위, 평균 낮은 순 상위 10):")
    for k, xs in sorted(by.items(), key=lambda kv: np.mean(kv[1]))[:10]:
        print(f"  {k:12s} n={len(xs):3d} 평균 {np.mean(xs):.2f} {T} 미만 {np.mean(np.array(xs) < T):.0%}")
    u = S.get("user/ai36", {})
    uv = sorted((x["score"], s) for s, x in u.items() if x["score"] is not None)
    print(f"\n사용자 폰트(user/ai36): 최소 5개 {[(round(a, 2), s) for a, s in uv[:5]]}, 점수 없는 슬롯 {sum(1 for x in u.values() if x['score'] is None)}개")
    nn = [s for s, x in u.items() if x["score"] is None]
    print("  점수 없는 슬롯(후보 2개 미만):", nn[:10])


if __name__ == "__main__":
    main()
