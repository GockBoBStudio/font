"""2단계 라벨 표본(H): 앱이 실제로 내보내는 중앙값(k=10) 조각만 약 250개를 일치도 구간별로 뽑는다.

못 본 폰트 일치도(k=10 raw) <0.30 / 0.30–0.45 / 0.45–0.60 / ≥0.60 = 50/50/50/40, 후보 1개 슬롯 30,
사용자 폰트(user/ai36) 일치도 낮은 순 20 + 후보 1개 슬롯 10. 구간마다 폰트당 상한, 4종(KEY_FONTS)은 낮은 두 구간에 반드시 포함한다.
화면에는 목표 자모·음절·슬롯만 나오고 폰트·일치도·구간은 나오지 않는다. 항목 순서는 섞는다.

실행: python ml/handwriting/pq_slot_pool_h.py
      python ml/handwriting/pq_labeler.py h      → labeler_h.html (내려받는 파일 labels_h.json)
"""
import collections
import json
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_slot_lib as lib  # noqa: E402

V1 = lib.ROOT / "ml/runs/piece_quality/v1"
BINS = [("lt30", 0.0, 0.30, 50), ("30to45", 0.30, 0.45, 50), ("45to60", 0.45, 0.60, 50), ("ge60", 0.60, 9.0, 40)]
FONT_CAP = 12


def main() -> None:
    rng = random.Random(20261004)
    table = json.loads((lib.DATA / "table.json").read_text(encoding="utf-8"))
    seen = [f for f in table if f != "user/ai36"]
    chosen, stats = [], {}

    def take(pool, n, cap, tag, must=()):
        by = collections.defaultdict(list)
        for f, s in pool:
            by[f].append(s)
        for f in by:
            rng.shuffle(by[f])
        pick, used = [], collections.Counter()
        for f in must:  # 반드시 포함할 폰트에서 먼저 3개
            for s in by.get(f, [])[:3]:
                pick.append((f, s, tag))
                used[f] += 1
        rest = [(f, s) for f, ss in by.items() for s in ss if (f, s, tag) not in pick]
        rng.shuffle(rest)
        for f, s in rest:
            if len(pick) >= n:
                break
            if used[f] < cap:
                pick.append((f, s, tag))
                used[f] += 1
        stats[tag] = (len(pool), len(pick), n)
        return pick

    for tag, lo, hi, n in BINS:
        pool = [(f, s) for f in seen for s, r in table[f].items() if r["k10_raw"] is not None and lo <= r["k10_raw"] < hi]
        must = lib.KEY_FONTS if tag in ("lt30", "30to45") else ()
        chosen += take(pool, n, FONT_CAP, tag, must)
    single = [(f, s) for f in seen for s, r in table[f].items() if r["n"] == 1]
    chosen += take(single, 30, 3, "single")
    u = table["user/ai36"]
    low = sorted((r["k10_raw"], s) for s, r in u.items() if r["k10_raw"] is not None)[:20]
    chosen += [("user/ai36", s, "user_low") for _, s in low]
    chosen += take([("user/ai36", s) for s, r in u.items() if r["n"] == 1], 10, 10, "user_single")
    stats["user_low"] = (len(u), 20, 20)
    rng.shuffle(chosen)

    items, syl, pcs, cache = [], [], [], {}
    for f, s, tag in chosen:
        d = cache.setdefault(f, lib.load(f))
        r = table[f][s]
        m = r["k10_med"]
        if m is None:  # 후보 1개 슬롯은 그 후보
            cs = lib.slot_candidates(d).get(d["slots"].index(s), [])
            if not cs:
                continue
            m = cs[0]
        ch = str(d["chars"][d["cand_syl"][m]])
        role = "LVT"[int(d["cand_role"][m])]
        items.append({"id": f"h-{len(items):04d}", "set": "h", "font": f, "char": ch, "role": role, "slot": s,
                      "auto_clean": bool(d["cand_rule"][m]), "stratum": tag, "n": r["n"], "structural": r["structural"],
                      "k10_raw": r["k10_raw"], "k10_dil": r["k10_dil"], "k10_ratio": r["k10_ratio"], "sib": r["sib"]})
        syl.append(d["syl"][d["cand_syl"][m]])
        pcs.append(lib.piece(d, m))
    np.savez_compressed(V1 / "h_items.npz", syllables=np.stack(syl), pieces=np.stack(pcs))
    (V1 / "h_items.json").write_text(json.dumps({"items": items, "skipped": [], "pool": len(chosen)}, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
    print(f"표본 {len(items)}개, 폰트 {len({it['font'] for it in items})}종")
    for k, (pool, got, want) in stats.items():
        print(f"  {k:12s} 풀 {pool:5d} → {got}/{want}")
    print("4종 포함:", {f: sum(1 for it in items if it['font'] == f) for f in lib.KEY_FONTS})


if __name__ == "__main__":
    main()
