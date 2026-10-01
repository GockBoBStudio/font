"""후보를 「잘 떼어지는 모음」으로 좁히면 채움률이 얼마나 오르나.

슬롯 = (자음, 모음 그룹, 받침 유무). 슬롯마다 후보 음절이 그룹 안의 여러 모음에 걸쳐 있다. 지금 앱은 그 후보를 무작위로 본다.
여기서는 후보를 「그 (자음, 그룹, 받침 유무)에서 모음별로 훈련 폰트에서 잰 깔끔 비율」 순으로 우선 본다.
순위표는 train 폰트(D3)로만 만들고 평가는 val 폰트와 사용자 글씨(ai36)에서 한다(순위가 평가로 새지 않는다).

비교(폰트마다, 후보 k개):
  random  그룹 안 후보에서 k개 무작위(지금)
  ranked  순위가 높은 모음의 후보부터 k개(같은 모음 안에서는 무작위)
  oracle  후보를 깔끔한 것부터(상한, 실제로는 알 수 없다)
규칙은 역할별(pq_cover.per_role_clean).

실행: python ml/handwriting/pq_cover_vowel.py [--fonts 10]
"""
import argparse
import collections
import json
import random
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "scripts"))
import pq_cover as pc  # noqa: E402  (slot_split을 불러 캐시 래핑까지 해 준다)
import slot_split as ss  # noqa: E402

AUX = ROOT / "ml/runs/aux_data"
OUT = ROOT / "ml/runs/piece_quality/cover"
V = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
KS = (1, 2, 3, 5, 10)


def rank_table() -> dict:
    """(초성 번호, 그룹 번호, 받침 유무) → 모음별 깔끔 비율. train 폰트의 D3 초성 조각에서만 만든다."""
    from importlib import import_module
    jamo_groups = ["ㅏㅐㅑㅒㅓㅔㅕㅖㅣ", "ㅗㅛ", "ㅜㅠ", "ㅡ", "ㅘㅙㅚㅢ", "ㅝㅞㅟ"]
    group_of = {v: gi for gi, g in enumerate(jamo_groups) for v in g}
    labels = json.loads((AUX / "d3_all_pieces_labels.json").read_text(encoding="utf-8"))
    n, ok = collections.Counter(), collections.Counter()
    for lab in labels:
        if lab["role"] != "L" or lab["label_kind"] == "broken_by_construction":
            continue
        v = V[lab["jung"]]
        key = (lab["cho"], group_of[v], lab["jong"] > 0, v)
        n[key] += 1
        ok[key] += lab["label_kind"] == "heuristic_clean"
    return {k: (ok[k] + 1) / (n[k] + 2) for k in n}  # 표본이 적은 칸은 0.5쪽으로 당긴다(라플라스)


def measure(ttf: Path, table: dict, rng: random.Random) -> dict:
    c = ss.collect(ttf)
    missing = sorted(c.missing)
    flags = pc.flags_for(c, missing, "role")
    slots = ss.slot_table()
    # 후보의 모음 = 음절에서 읽는다. 초성 슬롯만 다룬다(모음 선택이 초성 조각에 주는 영향을 본다).
    res = {"random": collections.defaultdict(list), "ranked": collections.defaultdict(list),
           "oracle": collections.defaultdict(list)}
    for s in missing:
        if not s.startswith("초성"):
            continue
        cands = c.per_slot.get(s, [])
        if not cands:
            continue
        fl = flags[s]
        jamo_groups = ["ㅏㅐㅑㅒㅓㅔㅕㅖㅣ", "ㅗㅛ", "ㅜㅠ", "ㅡ", "ㅘㅙㅚㅢ", "ㅝㅞㅟ"]
        group_of = {v: gi for gi, g in enumerate(jamo_groups) for v in g}
        info = []
        for (ch, role, ok, piece), f in zip(cands, fl):
            code = ord(ch) - 0xAC00
            cho, jung, jong = code // 588, code % 588 // 28, code % 28
            v = V[jung]
            info.append((table.get((cho, group_of[v], jong > 0, v), 0.5), f))
        for k in KS:
            hits = {"random": [], "ranked": [], "oracle": []}
            for _ in range(200):
                idx = list(range(len(info)))
                pick = rng.sample(idx, min(k, len(idx)))
                hits["random"].append(any(info[i][1] for i in pick))
                jitter = [(info[i][0] + rng.random() * 1e-6, i) for i in idx]
                top = [i for _, i in sorted(jitter, reverse=True)[:k]]
                hits["ranked"].append(any(info[i][1] for i in top))
                hits["oracle"].append(any(f for _, f in info))
            for name in hits:
                res[name][k].append(float(np.mean(hits[name])))
    return {name: {k: float(np.mean(v)) for k, v in d.items()} for name, d in res.items()} | {
        "n_initial_slots": sum(1 for s in missing if s.startswith("초성") and c.per_slot.get(s))}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts", type=int, default=10)
    ap.add_argument("--user", action="store_true")
    args = ap.parse_args()
    rng = random.Random(0)
    table = rank_table()
    val = json.loads((AUX / "splits_effective.json").read_text())["val"]
    targets = [(f, pc.FONTS / f"{f.replace('/', '__')}.ttf") for f in rng.sample(val, min(args.fonts, len(val)))]
    if args.user:
        targets.insert(0, ("user/ai36", ROOT / "target/handwriting/ai36.ttf"))
    out = {}
    for n, (name, path) in enumerate(targets, 1):
        out[name] = measure(path, table, rng)
        r = out[name]
        print(f"[{n}/{len(targets)}] {name}: 초성 슬롯 {r['n_initial_slots']}  k=3 random {r['random'][3]:.0%} ranked {r['ranked'][3]:.0%} "
              f"oracle {r['oracle'][3]:.0%} | k=5 random {r['random'][5]:.0%} ranked {r['ranked'][5]:.0%}", flush=True)
    (OUT / "cover_vowel.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n== 평균 (초성 슬롯의 후보가 있는 것 기준) ==")
    for k in KS:
        print(f"후보 {k:2d}개  random {np.mean([o['random'][k] for o in out.values()]):.1%}  "
              f"ranked {np.mean([o['ranked'][k] for o in out.values()]):.1%}  oracle {np.mean([o['oracle'][k] for o in out.values()]):.1%}")


if __name__ == "__main__":
    main()
