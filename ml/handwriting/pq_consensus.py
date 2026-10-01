"""학습 없이 슬롯 후보의 일치도로 생성 오류를 가릴 수 있나(G 라벨 173개로 평가).

슬롯마다 후보 조각(g_all.npz, 후보 전부)을 잉크 상자로 맞춰 32×32로 줄이고 후보끼리 IoU를 잰다.
  후보 점수 = 같은 슬롯 다른 후보와의 IoU 평균(중앙값 선택이 쓰는 것과 같다)
  슬롯 점수 = 후보 점수의 평균(후보들이 서로 비슷한 정도)
평가:
  1. 후보 단위: 후보 점수로 라벨 173개의 생성 오류를 가르는 AUC (오류 후보가 점수가 낮으면 AUC가 1에 가깝다)
  2. 슬롯 단위: 슬롯 점수로 「정상 후보가 하나도 없는 슬롯」(G에서 2개)을 가르는지, 점수 분포를 같이 본다
  3. 같은 슬롯 안에서 정상·오류가 섞인 슬롯(3개)에서 중앙값 선택이 정상을 고르는지

실행: python ml/handwriting/pq_consensus.py
"""
import collections
import json
from pathlib import Path

import numpy as np
from PIL import Image

V = Path(__file__).resolve().parents[2] / "ml/runs/piece_quality/v1"


def norm(p: np.ndarray) -> np.ndarray:
    ys, xs = np.nonzero(p)
    crop = Image.fromarray((p[ys.min():ys.max() + 1, xs.min():xs.max() + 1] * 255).astype(np.uint8))
    return np.asarray(crop.resize((32, 32))) > 127


def auc(pos: list, neg: list) -> float:
    """P(양성 점수 > 음성 점수); 동점은 0.5."""
    return float(np.mean([(p > n) + 0.5 * (p == n) for p in pos for n in neg]))


def main() -> None:
    meta = json.loads((V / "g_all.json").read_text(encoding="utf-8"))
    z = np.load(V / "g_all.npz")["pieces"]
    items = json.loads((V / "g_items.json").read_text(encoding="utf-8"))["items"]
    lab = {i["id"]: i["label"] for i in json.loads((V / "labels_g.json").read_text(encoding="utf-8"))}
    label_of = {(it["font"], it["slot"], it["char"]): lab[it["id"]] for it in items}

    slots = collections.defaultdict(list)
    for k, m in enumerate(meta):
        slots[(m["font"], m["slot"])].append(k)
    cand_score, slot_score = {}, {}
    for key, ks in slots.items():
        ns = [norm(z[k]) for k in ks]
        for a, k in zip(ns, ks):
            cand_score[k] = float(np.mean([(a & b).sum() / max((a | b).sum(), 1) for b in ns if b is not a]))
        slot_score[key] = float(np.mean([cand_score[k] for k in ks]))

    rows = []  # 라벨이 있는 후보
    for k, m in enumerate(meta):
        lb = label_of.get((m["font"], m["slot"], m["char"]))
        if lb is not None:
            rows.append({"k": k, "slot": (m["font"], m["slot"]), "score": cand_score[k], "bad": lb != "정상",
                         "medoid": m["is_medoid"]})
    print(f"후보 {len(meta)}개(슬롯 {len(slots)}개), 라벨 붙은 후보 {len(rows)}개, 오류 {sum(r['bad'] for r in rows)}개")
    bad = [r["score"] for r in rows if r["bad"]]
    good = [r["score"] for r in rows if not r["bad"]]
    print(f"\n[1 후보 단위] 일치도 평균: 오류 {np.mean(bad):.3f} / 정상 {np.mean(good):.3f}, 오류를 낮은 점수로 가르는 AUC "
          f"{auc(good, bad):.3f}")

    by = collections.defaultdict(list)
    for r in rows:
        by[r["slot"]].append(r)
    all_bad = {s for s, v in by.items() if all(x["bad"] for x in v)}
    mixed = {s for s, v in by.items() if any(x["bad"] for x in v) and not all(x["bad"] for x in v)}
    print(f"\n[2 슬롯 단위] 라벨 슬롯 {len(by)}개: 후보가 전부 오류 {len(all_bad)}개, 섞임 {len(mixed)}개, 전부 정상 {len(by) - len(all_bad) - len(mixed)}개")
    sc = sorted(((slot_score[s], s) for s in by), key=lambda t: t[0])
    for v, s in sc[:8]:
        tag = "전부 오류" if s in all_bad else ("섞임" if s in mixed else "정상")
        print(f"  낮은 일치도 {v:.3f} {s[0]:36s} {s[1]:26s} {tag}")
    ok_scores = [slot_score[s] for s in by if s not in all_bad]
    print(f"  전부 오류인 슬롯의 일치도: {[round(slot_score[s], 3) for s in all_bad]}")
    print(f"  나머지 슬롯 일치도: 최소 {min(ok_scores):.3f} 중앙 {np.median(ok_scores):.3f} 최대 {max(ok_scores):.3f}")

    inside = [r for r in rows if r["slot"] not in all_bad]
    ib = [r["score"] for r in inside if r["bad"]]
    ig = [r["score"] for r in inside if not r["bad"]]
    print(f"\n[1b 전부 오류인 슬롯을 뺀 후보 단위] 오류 {len(ib)}개: 일치도 평균 오류 {np.mean(ib):.3f} / 정상 {np.mean(ig):.3f}, "
          f"AUC {auc(ig, ib):.3f}")
    within = [(r["score"] - np.mean([x["score"] for x in by[r["slot"]]]), r["bad"]) for r in rows if r["slot"] in mixed]
    wb = [d for d, b in within if b]
    wg = [d for d, b in within if not b]
    print(f"[1c 섞인 슬롯 안에서 슬롯 평균을 뺀 점수] 오류 {len(wb)}개 정상 {len(wg)}개: AUC {auc(wg, wb):.3f}")

    print("\n[3 섞인 슬롯] 중앙값이 정상인가:")
    for s in sorted(mixed):
        med = [x for x in by[s] if x["medoid"]]
        print(f"  {s[0]:34s} {s[1]:24s} 정상 {sum(not x['bad'] for x in by[s])}/{len(by[s])} 중앙값 "
              f"{'오류' if med and med[0]['bad'] else '정상'}")


if __name__ == "__main__":
    main()
