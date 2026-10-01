"""P1: 사람 라벨(V1·V2)로 판정들의 통과 기준 불량률을 잰다.

지표(PIECE_QUALITY_PLAN 7절): 통과한 조각 중 불량 비율, 채움률(통과한 조각 / 전체), 정상 조각을 버린 비율.
불량 = 사람 라벨이 「정상」이 아닌 것(생성 오류·분할 오류·배치·크기 오류). 「판정 불가」는 제외한다.
같은 채움률에서 비교하려고 임계값을 훑어 (채움률, 불량률) 곡선을 만든다.

실행: python ml/handwriting/pq_eval.py
"""
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
V = ROOT / "ml/runs/piece_quality/v1"


def load():
    lab = {i["id"]: i["label"] for i in json.loads((V / "labels.json").read_text(encoding="utf-8"))}
    items = json.loads((V / "v1_items.json").read_text(encoding="utf-8"))["items"] + \
        json.loads((V / "v2_items.json").read_text(encoding="utf-8"))["items"]
    items = [i for i in items if lab[i["id"]] != "판정 불가"]
    return items, lab


def stats(passed: np.ndarray, bad: np.ndarray) -> dict:
    n_pass = int(passed.sum())
    return {"채움률": n_pass / len(passed),
            "통과 불량률": (bad & passed).sum() / n_pass if n_pass else float("nan"),
            "정상 버림률": (~bad & ~passed).sum() / max((~bad).sum(), 1)}


def auc(score: np.ndarray, bad: np.ndarray) -> float:
    p, n = score[bad], score[~bad]
    return float((p[:, None] < n[None, :]).mean() + 0.5 * (p[:, None] == n[None, :]).mean())


def report(name: str, items: list, lab: dict, score: dict | None, subset: str) -> None:
    sel = [i for i in items if subset == "all" or i["set"] == subset]
    bad = np.array([lab[i["id"]] != "정상" for i in sel])
    if score is None:  # 규칙: 자동 판정 깔끔이면 통과
        passed = np.array([bool(i["auto_clean"]) for i in sel])
        s = stats(passed, bad)
        print(f"  {name:10s} 채움 {s['채움률']:.0%} 통과 불량 {s['통과 불량률']:.1%} 정상 버림 {s['정상 버림률']:.0%}")
        return
    sc = np.array([score[i["id"]] for i in sel])
    row = [f"  {name:10s} AUC {auc(sc, bad):.3f} 값 {len(set(sc.tolist()))}종 |"]
    for th in (0.5, 0.9):
        s = stats(sc >= th, bad)
        row.append(f"τ≥{th}: 채움 {s['채움률']:.0%} 불량 {s['통과 불량률']:.1%} 버림 {s['정상 버림률']:.0%}")
    # 규칙(85%)과 조합: 깔끔 AND 점수
    for th in (0.5,):
        auto = np.array([bool(i["auto_clean"]) for i in sel])
        s = stats(auto & (sc >= th), bad)
        row.append(f"규칙+τ≥{th}: 채움 {s['채움률']:.0%} 불량 {s['통과 불량률']:.1%} 버림 {s['정상 버림률']:.0%}")
    print(" ".join(row))


def main() -> None:
    items, lab = load()
    scores = {n: json.loads((V / f"scores_{n}.json").read_text()) for n in ("ours", "m0_1000", "m0_3000")}
    for subset in ("v1", "v2", "all"):
        sel = [i for i in items if subset == "all" or i["set"] == subset]
        bad = sum(lab[i["id"]] != "정상" for i in sel)
        print(f"== {subset}: {len(sel)}개, 불량 {bad}개({bad / len(sel):.0%}) — 아무것도 안 거르면 통과 불량률이 이 값")
        report("규칙만", items, lab, None, subset)
        for n, s in scores.items():
            report(n, items, lab, s, subset)


if __name__ == "__main__":
    main()
