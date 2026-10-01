"""연결(붙은 획) 가설 점검: slot_split.split은 연결된 덩어리 하나를 통째로 한 역할에 준다.
그러면 자모가 붙은 음절은 (1) 덩어리 하나가 둘 이상의 역할 구역에 걸치고 (2) 그 조각에 다른 자모가 섞인다.

V1·V2·T 표본마다, 조각이 (a) 목표 역할 구역 밖에 있는 잉크 비율, (b) 조각이 속한 덩어리가 걸친 역할 수,
(c) 음절 전체에서 덩어리 하나가 둘 이상 역할에 15% 넘게 걸치는지(=붙음)를 재고 사람 라벨과 대조한다.

실행: python ml/handwriting/pq_touch_check.py
"""
import collections
import json
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "scripts"))
import slot_split as ss  # noqa: E402

V = ROOT / "ml/runs/piece_quality/v1"


def analyze(img: np.ndarray, regions, role: str) -> dict | None:
    masks = ss.role_masks(*regions, img)
    if masks is None:
        return None
    ink = img < ss.INK
    lab, n = ndimage.label(ink, structure=np.ones((3, 3)))
    sizes = ndimage.sum(ink, lab, range(1, n + 1))
    comps = [lab == k + 1 for k in range(n) if sizes[k] >= ss.MIN_PIXELS]
    fr = [[(c & m).sum() / c.sum() for m in masks] for c in comps]
    touching = sum(1 for f in fr if sum(x >= ss.TOUCH for x in f) >= 2)  # 둘 이상의 역할에 15% 넘게 걸친 덩어리
    r = "LVT".index(role)
    piece_frac_out = None
    return {"touching": touching, "n_comp": len(comps), "n_roles": len(masks), "r": r,
            "role_fracs": [sum(1 for f in fr if int(np.argmax(f)) == k) for k in range(len(masks))]}


def main() -> None:
    lab = {i["id"]: i["label"] for i in json.loads((V / "labels.json").read_text(encoding="utf-8"))}
    rows = []
    for which in ("v1", "v2"):
        meta = json.loads((V / f"{which}_items.json").read_text(encoding="utf-8"))["items"]
        z = np.load(V / f"{which}_items.npz")
        chars = sorted({m["char"] for m in meta})
        reg = ss.noto_regions(chars)
        for i, m in enumerate(meta):
            if m["char"] not in reg:
                continue
            a = analyze(z["syllables"][i], reg[m["char"]], m["role"])
            if a is None:
                continue
            piece = z["pieces"][i]
            ink = z["syllables"][i] < ss.INK
            masks = ss.role_masks(*reg[m["char"]], z["syllables"][i])
            in_role = (piece & masks[a["r"]]).sum() / max(piece.sum(), 1)
            rows.append({"label": lab[m["id"]], "auto_clean": m["auto_clean"], "touching": a["touching"],
                         "in_role": float(in_role), "share": float(piece.sum() / max(ink.sum(), 1)),
                         "role_empty": a["role_fracs"][a["r"]] == 0})
    print(f"표본 {len(rows)}개")
    for label in ("정상", "생성 오류", "분할 오류"):
        r = [x for x in rows if x["label"] == label]
        if not r:
            continue
        print(f"{label:6s} n={len(r):3d}  붙은 덩어리가 있는 음절 {np.mean([x['touching'] > 0 for x in r]):.0%}  "
              f"조각 중 목표 구역 안 잉크 비율 중앙 {np.median([x['in_role'] for x in r]):.2f}  "
              f"(0.8 미만 {np.mean([x['in_role'] < 0.8 for x in r]):.0%})")
    print("\n자동 판정별로 붙은 덩어리가 있는 음절 비율:")
    for clean in (True, False):
        r = [x for x in rows if x["auto_clean"] == clean]
        print(f"  자동 {'깔끔' if clean else '아님'} n={len(r)}  붙음 {np.mean([x['touching'] > 0 for x in r]):.0%}")
    ex = [x for x in rows if not x["auto_clean"]]
    t = collections.Counter((x["touching"] > 0, x["label"]) for x in ex)
    print("\n자동 '아님' 조각 중 (붙음 여부, 사람 라벨):")
    for k, v in sorted(t.items()):
        print(f"  붙음={k[0]!s:5s} {k[1]:6s} {v}")


if __name__ == "__main__":
    main()
