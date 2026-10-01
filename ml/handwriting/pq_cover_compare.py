"""pq_cover 결과 두 개(음절 전체 규칙 / 역할별 규칙)를 같은 폰트끼리 비교한다.

실행: python ml/handwriting/pq_cover_compare.py
"""
import collections
import json
from pathlib import Path

import numpy as np

D = Path(__file__).resolve().parents[2] / "ml/runs/piece_quality/cover"


def main() -> None:
    R = {}
    for rule in ("syllable", "role"):
        raw = json.loads((D / f"cover_{rule}.json").read_text(encoding="utf-8"))
        R[rule] = {k: v for k, v in raw.items() if "error" not in v}
        print(f"{rule}: 폰트 {len(R[rule])}종, 실패 {len(raw) - len(R[rule])}종")
    common = sorted(set(R["syllable"]) & set(R["role"]))
    print(f"공통 폰트 {len(common)}종\n")
    for rule, title in (("syllable", "음절 전체 규칙(지금 앱)"), ("role", "역할별 규칙")):
        v = [R[rule][f] for f in common]
        nc = [len(x["no_clean"]) / x["missing"] for x in v]
        print(f"[{title}] 깔끔한 후보가 하나도 없는 슬롯: 평균 {100 * np.mean(nc):.1f}% (최소 {100 * min(nc):.1f}, 최대 {100 * max(nc):.1f})")
        print("  후보 수별 채워지는 슬롯:", {k: f"{100 * np.mean([x['at_k'][k] for x in v]):.0f}%" for k in ("1", "3", "5", "10", "20")})
        for role in ("초성", "중성", "종성"):
            tot = sum(x["by_role"][role][0] for x in v)
            got = sum(x["by_role"][role][1] for x in v)
            print(f"  {role}: 채울 수 있는 슬롯 {got}/{tot} ({100 * got / tot:.1f}%)")
        print()
    cnt = collections.Counter(s for f in common for s in R["role"][f]["no_clean"])
    print("역할별 규칙으로도 못 채워지는 슬롯(폰트 11종 중 몇 종에서):", cnt.most_common(15))
    print("모든 폰트에서 못 채워지는 슬롯 수:", sum(1 for c in cnt.values() if c == len(common)),
          "/ 한 폰트 이상에서:", len(cnt))


if __name__ == "__main__":
    main()
