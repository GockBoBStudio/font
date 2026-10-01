"""생성 오류율이 「생성기가 학습에서 본 폰트(train) / 못 본 폰트(val)」에 따라 갈리는지 본다.

사람 라벨 3종(labels.json=V1·V2, labels_t.json=T, labels_m.json=M)을 문체 폰트의 분할(splits_effective.json)에 붙이고,
분할별 라벨 분포를 센다. 역할이 섞이지 않게 초성(L)만 따로도 센다. M은 초성뿐이다.

실행: python ml/handwriting/pq_split_check.py
"""
import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
V = ROOT / "ml/runs/piece_quality/v1"
SPL = json.loads((ROOT / "ml/runs/aux_data/splits_effective.json").read_text())
SPLIT = {f: k for k, fonts in SPL.items() for f in fonts}


def main() -> None:
    rows = []
    for lab, items in (("labels.json", ("v1_items.json", "v2_items.json")), ("labels_t.json", ("t_items.json",)),
                       ("labels_m.json", ("m_items.json",))):
        label = {i["id"]: i["label"] for i in json.loads((V / lab).read_text(encoding="utf-8"))}
        meta = {}
        for it in items:
            for m in json.loads((V / it).read_text(encoding="utf-8"))["items"]:
                meta[m["id"]] = m
        for k, v in label.items():
            m = meta[k]
            rows.append({"set": m["set"], "font": m["font"], "split": SPLIT.get(m["font"], "없음"), "role": m["role"],
                         "label": v, "auto_clean": m.get("auto_clean")})
    print("분할 키:", {k: len(v) for k, v in SPL.items()})
    for title, sel in (("전체", lambda r: True), ("초성(L)만", lambda r: r["role"] == "L"),
                       ("규칙 통과(auto_clean)만", lambda r: bool(r["auto_clean"])),
                       ("규칙 통과 + 초성", lambda r: bool(r["auto_clean"]) and r["role"] == "L")):
        print(f"\n== {title}")
        by = collections.defaultdict(collections.Counter)
        for r in rows:
            if sel(r):
                by[(r["set"], r["split"])][r["label"]] += 1
        for (s, sp), c in sorted(by.items()):
            n = sum(c.values())
            print(f"  {s:3s} 폰트분할={sp:4s} n={n:4d} 정상 {c['정상']:4d} 생성오류 {c['생성 오류']:3d} ({c['생성 오류'] / n:.0%}) "
                  f"분할오류 {c['분할 오류']:3d} 그 외 {n - c['정상'] - c['생성 오류'] - c['분할 오류']}")


if __name__ == "__main__":
    main()
