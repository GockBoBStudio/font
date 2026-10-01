"""규칙(자동 깔끔)이 통과시킨 조각의 불량 구성과, 표본 추출의 치우침을 바로잡은 가중치를 잰다.

V1은 (역할 × 자동판정) 6칸에 균등하게 뽑았다. 그래서 채움률·전체 불량률은 표본 추출의 결과일 뿐 실제 값이 아니다.
실제 풀의 자동 깔끔 비율(pq_pool 로그의 풀 크기가 아니라 역할별 깔끔 후보 수)로 다시 가중해야 한다.

실행: python ml/handwriting/pq_rule_check.py
"""
import collections
import json
from pathlib import Path

V = Path(__file__).resolve().parents[2] / "ml/runs/piece_quality/v1"


def main() -> None:
    lab = {i["id"]: i["label"] for i in json.loads((V / "labels.json").read_text(encoding="utf-8"))}
    for which in ("v1", "v2"):
        items = json.loads((V / f"{which}_items.json").read_text(encoding="utf-8"))["items"]
        passed = [lab[i["id"]] for i in items if i["auto_clean"]]
        rej = [lab[i["id"]] for i in items if not i["auto_clean"]]
        cp, cr = collections.Counter(passed), collections.Counter(rej)
        print(f"{which} 규칙 통과 {len(passed)}개: {dict(cp)}  → 분할 오류 {cp['분할 오류']}개")
        print(f"{which} 규칙 탈락 {len(rej)}개: {dict(cr)}  → 정상 {cr['정상']}개({cr['정상'] / len(rej):.0%})")


if __name__ == "__main__":
    main()
