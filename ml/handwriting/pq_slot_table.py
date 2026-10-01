"""슬롯별 표: 폰트×슬롯마다 후보 수, 일치도 변형 3가지(raw/dil/ratio), k=10·k=5·전체 후보, 중앙값 후보, 후보 1개 슬롯의 대체 신호.

k 선택은 고정 시드 0이다(앱 기준 k=10이 기본). 후보가 1개뿐인 슬롯(후보 2개 미만)은 일치도가 없다:
  structural  이 슬롯을 갖는 음절이 11,172자 중 몇 개인지(참고 36자 제외). 후보가 모자란 이유가 구조적인지(≤1) 후보 수 제한 때문인지 본다.
  sib         같은 역할·같은 자모의 다른 슬롯(후보 2개 이상) 중앙값 조각과의 IoU 중앙값(슬롯 간 일치도)

실행: python ml/handwriting/pq_slot_table.py
결과: ml/runs/piece_quality/slot_data/table.json
"""
import collections
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_slot_lib as lib  # noqa: E402


def build_font(font: str) -> dict:
    d = lib.load(font)
    cands = lib.slot_candidates(d)
    slots = d["slots"]
    rows, med_piece = {}, {}
    for si, s in enumerate(slots):
        cs = cands.get(si, [])
        row = {"n": len(cs), "structural": d["structural"][s]}
        for tag, k in (("k10", 10), ("k5", 5), ("all", 10 ** 6)):
            sel = lib.pick_k(cs, k, 0)
            pcs = [lib.piece(d, m) for m in sel]
            for var, dil in (("raw", 0), ("dil", 2)):
                per, sc, med = lib.agreement(pcs, dil)
                row[f"{tag}_{var}"] = sc
                if var == "raw":
                    row[f"{tag}_med"] = int(sel[med]) if sel else None
        if row["k10_med"] is not None:
            med_piece[s] = lib.piece(d, row["k10_med"])
        rows[s] = row
    for tag in ("k10", "k5", "all"):
        v = [r[f"{tag}_raw"] for r in rows.values() if r[f"{tag}_raw"] is not None]
        med = float(np.median(v)) if v else 1.0
        for r in rows.values():
            r[f"{tag}_ratio"] = None if r[f"{tag}_raw"] is None else r[f"{tag}_raw"] / med
    # 후보 1개 슬롯의 슬롯 간 일치도
    by_jamo = collections.defaultdict(list)
    for s in slots:
        by_jamo[s.split("(")[0]].append(s)
    for s, r in rows.items():
        r["sib"] = None
        if r["n"] >= 1 and r["n"] < 2 and r["k10_med"] is not None:
            mine = lib.norm(med_piece[s])
            sib = [lib.norm(med_piece[o]) for o in by_jamo[s.split("(")[0]] if o != s and o in med_piece and rows[o]["n"] >= 2]
            if sib:
                r["sib"] = float(np.median([(mine & b).sum() / max((mine | b).sum(), 1) for b in sib]))
    return rows


def main() -> None:
    table = {}
    for f in lib.fonts():
        table[f] = build_font(f)
        v = [r["k10_raw"] for r in table[f].values() if r["k10_raw"] is not None]
        print(f"{f}: 슬롯 {len(table[f])}개, 점수 {len(v)}개, k=10 중앙 {np.median(v):.2f}", flush=True)
    (lib.DATA / "table.json").write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    print(f"완료: 폰트 {len(table)}개 → {lib.DATA / 'table.json'}")


if __name__ == "__main__":
    main()
