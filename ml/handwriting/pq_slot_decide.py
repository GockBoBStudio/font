"""3단계: 라벨이 오면 명령 하나로 결론을 낸다. 규칙은 라벨을 보기 전에 정했다(PIECE_QUALITY_PLAN.md 14절).

  (a) 자동으로 채운 슬롯의 불량률 상한 15%(처음 3%였으나 라벨 결과를 본 뒤 사용자가 10%, 15%로 올렸다, PIECE_QUALITY_PLAN 14절)   (b) 「써 주세요」 글자 수 상한: 중앙값 20자
라벨 불량 = 정상이 아닌 모든 라벨(생성 오류·분할 오류·배치 오류·판정 불가).

절차
  1. 못 본 폰트를 폰트 단위로 절반(A/B)으로 나눈다. KEY_FONTS는 A에 1805·913, B에 grandifloraone·HealthsetGothic, 나머지는 정렬 순서대로 번갈아.
  2. 일치도 변형(k10_raw / k10_dil / k10_ratio)마다, A에서 「점수가 임계값 이상인 슬롯의 불량률 ≤ 상한」를 만족하는 가장 낮은 임계값을 고른다.
     (라벨 표본은 구간별로 뽑은 것이라 표본 평균이 전체 불량률이 아니다. 전체 슬롯 수 가중치로 보정한다: 구간별 불량률 × 그 구간 전체 슬롯 수.)
  3. B에서 그 임계값으로 자동 채움 불량률(가중)과 「써 주세요」 슬롯 수(폰트당 평균·중앙값, 사용자 폰트 별도)를 잰다.
  4. 변형 중 B의 「써 주세요」 중앙값이 가장 작고 불량률 상한을 만족하는 것을 쓴다. 만족하는 변형이 없으면 그렇게 보고한다.
  5. 폰트 실패 기준 f: KEY_FONTS 라벨의 불량률이 높은 폰트와 낮은 폰트를 가르는 폰트 일치도(슬롯 점수 중앙값) 경계. 라벨이 모자라면 정하지 않는다고 보고한다.
  6. 후보 1개 슬롯: 라벨 불량률이 상한 이하면 그냥 쓴다, 아니면 sib(슬롯 간 일치도)로 임계값을 같은 방식으로 찾고, 그래도 안 되면 모두 써 달라고 한다.

실행: python ml/handwriting/pq_slot_decide.py
"""
import collections
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_slot_lib as lib  # noqa: E402

V1 = lib.ROOT / "ml/runs/piece_quality/v1"
BAD_MAX, ASK_MAX = 0.15, 20
VARIANTS = ["k10_raw", "k10_dil", "k10_ratio"]
BIN_EDGES = [0.0, 0.30, 0.45, 0.60, 9.0]  # raw 기준 구간(표본 추출 구간)과 같다


def split_fonts(fonts: list) -> tuple:
    a, b = {"noonnu/1805", "noonnu/913"}, {"google/grandifloraone", "manual/hangria/HealthsetGothicTTF"}
    rest = sorted(f for f in fonts if f not in a | b and f != "user/ai36")
    for i, f in enumerate(rest):
        (a if i % 2 == 0 else b).add(f)
    return a & set(fonts), b & set(fonts)


def weighted_bad(rows, table, var, thr):
    """var 점수가 thr 이상인 슬롯의 불량률을 구간(raw) 가중으로 추정한다. rows: 라벨된 항목(stratum, bad, 점수)."""
    num = den = 0.0
    for lo, hi in zip(BIN_EDGES[:-1], BIN_EDGES[1:]):
        sel = [r for r in rows if lo <= r["k10_raw"] < hi and r[var] is not None and r[var] >= thr]
        allsl = sum(1 for f in {r["font"] for r in rows} for r0 in table[f].values()
                    if r0["k10_raw"] is not None and lo <= r0["k10_raw"] < hi and r0[var] is not None and r0[var] >= thr)
        if sel and allsl:
            num += np.mean([r["bad"] for r in sel]) * allsl
            den += allsl
    return (num / den) if den else None, den


def main() -> None:
    table = json.loads((lib.DATA / "table.json").read_text(encoding="utf-8"))
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else V1 / "labels_h.json"  # 인자는 시험용(가짜 라벨) 경로
    lab = {i["id"]: i["label"] for i in json.loads(path.read_text(encoding="utf-8"))}
    items = json.loads((V1 / "h_items.json").read_text(encoding="utf-8"))["items"]
    rows = [{**it, "label": lab[it["id"]], "bad": lab[it["id"]] != "정상"} for it in items if it["id"] in lab]
    print(f"라벨 {len(rows)}개 / 표본 {len(items)}개: " + str(dict(collections.Counter(r["label"] for r in rows))))
    seen = [r for r in rows if r["font"] != "user/ai36"]
    A, B = split_fonts(sorted({r["font"] for r in seen}))
    print(f"\n[분할] A {len(A)}종, B {len(B)}종 (A: {sorted(A)[:4]}…)")
    print("\n[구간별 불량률(못 본 폰트, 라벨 표본)]")
    for tag in ("lt30", "30to45", "45to60", "ge60", "single"):
        s = [r for r in seen if r["stratum"] == tag]
        if s:
            print(f"  {tag:7s} n={len(s):3d} 불량 {np.mean([r['bad'] for r in s]):.0%} (생성 오류 {sum(r['label'] == '생성 오류' for r in s)}, "
                  f"분할 오류 {sum(r['label'] == '분할 오류' for r in s)})")
    ua = [r for r in rows if r["font"] == "user/ai36"]
    print(f"  사용자 폰트 n={len(ua)} 불량 {np.mean([r['bad'] for r in ua]):.0%} 라벨: {dict(collections.Counter(r['label'] for r in ua))}")

    ra = [r for r in seen if r["font"] in A and r["stratum"] != "single"]
    rb = [r for r in seen if r["font"] in B and r["stratum"] != "single"]
    best = None
    print("\n[임계값 선택(A) → 평가(B)]")
    for var in VARIANTS:
        vals = sorted({r[var] for r in ra if r[var] is not None})
        thr = None
        for t in vals:
            bad, n = weighted_bad(ra, table, var, t)
            if bad is not None and bad <= BAD_MAX:
                thr = t
                break
        if thr is None:
            print(f"  {var}: A에서 불량률 {BAD_MAX:.0%} 이하를 만족하는 임계값 없음")
            continue
        bad_b, n_b = weighted_bad(rb, table, var, thr)
        ask = [sum(1 for r0 in table[f].values() if r0["k10_raw"] is not None and r0[var] is not None and r0[var] < thr) for f in B]
        print(f"  {var}: 임계값 {thr:.3f}, B 자동 채움 불량률 {bad_b if bad_b is None else f'{bad_b:.1%}'} (슬롯 {n_b:.0f}개), "
              f"B 폰트 써 주세요 슬롯 중앙값 {np.median(ask):.0f}개 평균 {np.mean(ask):.0f}개 최대 {max(ask)}")
        if bad_b is not None and bad_b <= BAD_MAX and (best is None or np.median(ask) < best[2]):
            best = (var, thr, float(np.median(ask)))
    if best:
        print(f"\n▶ 채택: {best[0]} ≥ {best[1]:.3f} (B 평가 불량률 상한 {BAD_MAX:.0%} 만족, 써 주세요 중앙값 {best[2]:.0f}개; 기준 {ASK_MAX}자)")
        u = table["user/ai36"]
        ask_u = sum(1 for r0 in u.values() if r0["k10_raw"] is not None and r0[best[0]] is not None and r0[best[0]] < best[1])
        none_u = sum(1 for r0 in u.values() if r0["k10_raw"] is None)
        print(f"  사용자 폰트: 임계값 미만 {ask_u}개 + 후보 1개라 점수 없음 {none_u}개 (아래 후보 1개 슬롯 판정에 따라 처리)")
    else:
        print(f"\n▶ 채택 가능한 변형 없음: 불량률 {BAD_MAX:.0%} 상한을 B에서 만족하는 임계값이 없다. 이 경우 자동 채움 슬롯 전체에 사용자 확인이 필요하다.")

    sg = [r for r in seen if r["stratum"] == "single"]
    if sg:
        bad_s = np.mean([r["bad"] for r in sg])
        print(f"\n[후보 1개 슬롯] 라벨 n={len(sg)} 불량률 {bad_s:.1%}: " +
              ("상한 이하라 그냥 쓴다" if bad_s <= BAD_MAX else "상한 초과: sib(슬롯 간 일치도) 확인 필요"))
        have = [r for r in sg if r["sib"] is not None]
        if bad_s > BAD_MAX and have:
            for t in sorted({r["sib"] for r in have}):
                s = [r for r in have if r["sib"] >= t]
                if s and np.mean([r["bad"] for r in s]) <= BAD_MAX:
                    print(f"  sib ≥ {t:.3f}이면 불량률 {np.mean([r['bad'] for r in s]):.1%} (n={len(s)}, 슬롯 중 {len(s)}/{len(have)}개 유지)")
                    break
            else:
                print("  sib로 상한을 만족하는 임계값 없음: 후보 1개 슬롯은 모두 써 달라고 한다")

    key = collections.defaultdict(list)
    for r in seen:
        if r["font"] in lib.KEY_FONTS:
            key[r["font"]].append(r["bad"])
    print("\n[폰트 실패 기준 참고] KEY_FONTS 라벨 불량률 / 폰트 일치도 중앙값")
    for f in lib.KEY_FONTS:
        v = [r["k10_raw"] for r in table[f].values() if r["k10_raw"] is not None]
        print(f"  {f:36s} 불량 {np.mean(key[f]) if key[f] else float('nan'):.0%} (n={len(key[f])}) 폰트 일치도 중앙 {np.median(v):.2f}")


if __name__ == "__main__":
    main()
