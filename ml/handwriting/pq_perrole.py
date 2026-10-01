"""규칙을 「역할별」로 바꾸면 무엇이 달라지나: split()의 음절 전체 조건(every_role)을 빼고 사람 라벨 310개를 다시 판정한다.

split()은 한 덩어리가 둘 이상의 역할에 걸치면 그 음절의 모든 역할을 「깔끔하지 않음」으로 만든다(every_role).
data_relabel_d3.py(T의 자동판정)는 이 조건 없이 역할마다 따로 본다. 그래서 V1·V2(음절 전체 규칙)와 T(역할별 규칙)의
통과율 차이는 규칙 차이일 수 있다. 같은 규칙으로 V1·V2를 다시 판정해 비교한다.

역할별 규칙: 그 역할에 배정된 덩어리(가장 큰 비율이 그 역할)마다, 그 역할에 TOUCH 이상 걸친 모든 덩어리의 그 역할 비율이 PURE 이상.
실행: python ml/handwriting/pq_perrole.py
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


def per_role_clean(img: np.ndarray, masks: list, r: int) -> bool:
    ink = img < ss.INK
    labels, n = ndimage.label(ink, structure=np.ones((3, 3)))
    sizes = ndimage.sum(ink, labels, range(1, n + 1))
    comps = [labels == k + 1 for k in range(n) if sizes[k] >= ss.MIN_PIXELS]
    fr = [[(c & m).sum() / c.sum() for m in masks] for c in comps]
    touching = [f for f in fr if f[r] >= ss.TOUCH]
    return bool(touching) and all(f[r] >= ss.PURE for f in touching)


def main() -> None:
    lab = {i["id"]: i["label"] for i in json.loads((V / "labels.json").read_text(encoding="utf-8"))}
    lab.update({i["id"]: i["label"] for i in json.loads((V / "labels_t.json").read_text(encoding="utf-8"))})
    rows = []
    for which in ("v1", "v2", "t"):
        meta = json.loads((V / f"{which}_items.json").read_text(encoding="utf-8"))["items"]
        z = np.load(V / f"{which}_items.npz")
        reg = ss.noto_regions(sorted({m["char"] for m in meta}))
        for i, m in enumerate(meta):
            if m["char"] not in reg:
                continue
            img = z["syllables"][i]
            masks = ss.role_masks(*reg[m["char"]], img)
            if masks is None:
                continue
            rows.append({"set": which, "label": lab[m["id"]], "role": m["role"], "old": bool(m["auto_clean"]),
                         "new": per_role_clean(img, masks, "LVT".index(m["role"]))})
    for which in ("v1", "v2", "t", "v1+v2"):
        r = [x for x in rows if x["set"] in which.split("+")]
        print(f"== {which} ({len(r)}개)")
        for name in ("old", "new"):
            p = [x for x in r if x[name]]
            q = [x for x in r if not x[name]]
            cp, cq = collections.Counter(x["label"] for x in p), collections.Counter(x["label"] for x in q)
            title = "음절 전체 규칙" if name == "old" else "역할별 규칙  "
            print(f"  {title}: 통과 {len(p):3d} (정상 {cp['정상']}, 생성 오류 {cp['생성 오류']}, 분할 오류 {cp['분할 오류']}) | "
                  f"탈락 {len(q):3d} (정상 {cq['정상']} = 탈락의 {cq['정상'] / max(len(q), 1):.0%}, 분할 오류 {cq['분할 오류']})")
    r = [x for x in rows if x["set"] in ("v1", "v2")]
    normal = [x for x in r if x["label"] == "정상"]
    split_err = [x for x in r if x["label"] == "분할 오류"]
    print(f"\nV1+V2 정상 {len(normal)}개: 음절 전체 규칙 통과 {sum(x['old'] for x in normal)} → 역할별 규칙 통과 {sum(x['new'] for x in normal)}")
    print(f"V1+V2 분할 오류 {len(split_err)}개: 음절 전체 규칙 통과 {sum(x['old'] for x in split_err)} → 역할별 규칙 통과 {sum(x['new'] for x in split_err)}  (새 규칙이 새는 분할 오류)")


if __name__ == "__main__":
    main()
