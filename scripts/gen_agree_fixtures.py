"""슬롯 일치도(`font_core::consensus`)의 기준 데이터를 만든다. 파이썬 `pq_slot_lib`가 오라클이다.

실제 슬롯 데이터(`ml/runs/piece_quality/slot_data`, git 제외)에서 슬롯을 고르고, 후보 조각과 raw·dil(2픽셀) 일치도를 적는다.
고르는 슬롯: 사용자 폰트에서 점수가 낮은 순·높은 순, 일치도가 낮은 폰트(noonnu/1805)에서 낮은 순, 후보 수가 2·3·10인 슬롯.

    uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' --with scipy python3 scripts/gen_agree_fixtures.py
"""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import pq_slot_lib as lib  # noqa: E402

OUT = ROOT / "fixtures/split/agree_golden.json"


def pack_little(mask: np.ndarray) -> str:
    return np.packbits(mask.reshape(-1), bitorder="little").tobytes().hex()


def case(d: dict, si: int, cands: list) -> dict:
    pcs = [lib.piece(d, m) for m in cands]
    out = {"font": d["font"], "slot": d["slots"][si], "pieces": [pack_little(p) for p in pcs]}
    for tag, dil in (("raw", 0), ("dil", 2)):
        per, score, med = lib.agreement(pcs, dil)
        out[tag] = {"per": per, "score": score, "medoid": med}
    return out


def main() -> None:
    cases = []
    for font, picks in (("user/ai36", 5), ("noonnu/1805", 3), ("noonnu/913", 2)):
        d = lib.load(font)
        cs = lib.slot_candidates(d)
        scored = []
        for si, ms in cs.items():
            if len(ms) >= 2:
                _, score, _ = lib.agreement([lib.piece(d, m) for m in ms[:10]])
                scored.append((score, si))
        scored.sort()
        chosen = [si for _, si in scored[:picks]]
        if font == "user/ai36":
            chosen += [si for _, si in scored[-2:]]
            by_n = {}
            for si, ms in cs.items():
                by_n.setdefault(len(ms), si)
            chosen += [by_n[n] for n in (2, 3, 10) if n in by_n]
        for si in dict.fromkeys(chosen):
            cases.append(case(d, si, lib.pick_k(cs[si], 10, 0)))
    OUT.write_text(json.dumps({"size": 128, "norm": 32, "dilate": 2, "cases": cases}, ensure_ascii=False), encoding="utf-8")
    print(f"{len(cases)}개 슬롯 → {OUT} ({OUT.stat().st_size / 1e3:.0f}KB)")


if __name__ == "__main__":
    main()
