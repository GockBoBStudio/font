"""P2: 학습용으로 사람이 라벨할 조각 표본(T)을 뽑는다. V1·V2(평가용)와 폰트·음절이 겹치지 않는다.

이미 만들어 둔 D2(train 폰트 200종의 AI 음절)와 D3(거기서 slot_split으로 뗀 조각)에서 뽑는다. 새로 생성하지 않는다.
- 인위 훼손(broken_by_construction)은 뺀다(사람이 볼 이유가 없다).
- 규칙이 통과시킨 조각(heuristic_clean)을 더 많이 뽑는다: 실제로 걸러야 할 생성 오류가 여기 있다.
- 역할(초·중·종)과 자모가 한쪽으로 쏠리지 않게, 폰트당·(역할,자모)당 상한을 둔다.

실행: python ml/handwriting/pq_pool_t.py [--total 300] [--clean-frac 0.7]
결과: ml/runs/piece_quality/v1/t_items.{npz,json}  (pq_pool.py 결과와 같은 형식, id는 t-0000 …)
"""
import argparse
import collections
import json
import random
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
AUX = ROOT / "ml/runs/aux_data"
OUT = ROOT / "ml/runs/piece_quality/v1"

JAMO = {
    "L": "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ",
    "V": "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ",
    "T": " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ",
}
ROLE_NAME = {"L": "초성", "V": "중성", "T": "종성"}


def pick(cands: list[int], labels: list[dict], n: int, font_cap: int, jamo_cap: int, rng: random.Random) -> list[int]:
    rng.shuffle(cands)
    per_font, per_jamo, out = collections.Counter(), collections.Counter(), []
    for i in cands:
        lab = labels[i]
        key = (lab["role"], lab["target_jamo_id"])
        if per_font[lab["font"]] >= font_cap or per_jamo[key] >= jamo_cap:
            continue
        per_font[lab["font"]] += 1
        per_jamo[key] += 1
        out.append(i)
        if len(out) == n:
            break
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--total", type=int, default=300)
    ap.add_argument("--clean-frac", type=float, default=0.7)
    ap.add_argument("--seed", type=int, default=20261001)
    args = ap.parse_args()
    rng = random.Random(args.seed)

    labels = json.loads((AUX / "d3_all_pieces_labels.json").read_text(encoding="utf-8"))
    pieces = np.load(AUX / "d3_all_pieces_images.npz")["images"]
    syllables = np.load(AUX / "d2_images.npz")["images"]
    d2 = json.loads((AUX / "d2_labels.json").read_text(encoding="utf-8"))
    used = {(i["font"], i["char"]) for w in ("v1", "v2")
            for i in json.loads((OUT / f"{w}_items.json").read_text(encoding="utf-8"))["items"]}

    chosen = []
    for kind, share in (("heuristic_clean", args.clean_frac), ("heuristic_fail", 1 - args.clean_frac)):
        for role in "LVT":
            pool = [i for i, lab in enumerate(labels)
                    if lab["label_kind"] == kind and lab["role"] == role and (lab["font"], lab["char"]) not in used]
            n = round(args.total * share / 3)
            got = pick(pool, labels, n, font_cap=2, jamo_cap=6, rng=rng)
            print(f"{kind:16s} {role} 풀 {len(pool):5d} → {len(got)}/{n}")
            chosen += got
    rng.shuffle(chosen)

    items, syl, msk = [], [], []
    for k, i in enumerate(chosen):
        lab = labels[i]
        src = lab["source_index"]
        assert d2[src]["font"] == lab["font"] and d2[src]["char"] == lab["char"], "source_index 불일치"
        jamo = JAMO[lab["role"]][lab["target_jamo_id"]]
        items.append({"id": f"t-{k:04d}", "set": "t", "font": lab["font"], "char": lab["char"], "role": lab["role"],
                      "slot": f"{ROLE_NAME[lab['role']]} {jamo}", "auto_clean": lab["label_kind"] == "heuristic_clean",
                      "d3_index": i})
        syl.append(syllables[src])
        msk.append(pieces[i] == 0)  # D3 조각은 0 = 조각 픽셀
    np.savez_compressed(OUT / "t_items.npz", syllables=np.stack(syl), pieces=np.stack(msk))
    (OUT / "t_items.json").write_text(json.dumps({"items": items, "skipped": [], "pool": len(labels)},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")
    cnt = collections.Counter((it["role"], it["auto_clean"]) for it in items)
    print(f"표본 {len(items)}개, 폰트 {len({it['font'] for it in items})}종, 칸별 {dict(sorted(cnt.items()))}")


if __name__ == "__main__":
    main()
