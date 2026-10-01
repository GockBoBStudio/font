"""생성 오류가 KS X 1001 밖의 음절에 몰려 있나: DM-Font는 KS X 1001로만 학습돼서 밖의 음절은 원래 약하다.

V1·V2·T의 사람 라벨을 음절이 KS X 1001 안인지로 나눠 생성 오류율을 본다. 몰려 있으면 후보를 KS 안에서 먼저 고르는
것만으로 상당 부분이 해결된다(학습이 필요 없다).
실행: python ml/handwriting/pq_ks_check.py
"""
import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
V = ROOT / "ml/runs/piece_quality/v1"


def ks_set() -> set:
    text = (ROOT / "crates/font_core/src/ks_x_1001.rs").read_text(encoding="utf-8")
    return {c for c in text if 0xAC00 <= ord(c) <= 0xD7A3}


def main() -> None:
    ks = ks_set()
    print(f"KS X 1001 한글 {len(ks)}자")
    lab = {}
    for f in ("labels.json", "labels_t.json"):
        lab.update({i["id"]: i["label"] for i in json.loads((V / f).read_text(encoding="utf-8"))})
    for which in ("v1", "v2", "t"):
        items = json.loads((V / f"{which}_items.json").read_text(encoding="utf-8"))["items"]
        for inside in (True, False):
            r = [lab[i["id"]] for i in items if (i["char"] in ks) == inside]
            if not r:
                continue
            c = collections.Counter(r)
            print(f"{which:3s} KS {'안' if inside else '밖'} n={len(r):3d}  정상 {c['정상']} 생성 오류 {c['생성 오류']} "
                  f"분할 오류 {c['분할 오류']}  생성 오류율 {c['생성 오류'] / len(r):.0%}")
    items = [i for w in ("v1", "v2") for i in json.loads((V / f"{w}_items.json").read_text(encoding="utf-8"))["items"]]
    passed = [i for i in items if i["auto_clean"]]
    for inside in (True, False):
        r = [lab[i["id"]] for i in passed if (i["char"] in ks) == inside]
        c = collections.Counter(r)
        print(f"V1+V2 규칙 통과 & KS {'안' if inside else '밖'} n={len(r)}  생성 오류율 {c['생성 오류'] / max(len(r), 1):.0%}")


if __name__ == "__main__":
    main()
