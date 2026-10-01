"""부품 참조(composite) 폰트 전수 조사: 분할 모델의 정답(초·중·종 픽셀)을 자동으로 만들 수 있는 폰트가 몇 종인가.

폰트마다 한글 음절 글리프를 표본(최대 400자)으로 읽어 「글리프가 부품 2~3개의 composite」인 비율을 잰다.
`vg_measure.composite_parts`와 같은 판정이다(부품 글리프가 자모 하나씩이라 픽셀 정답을 그대로 뽑을 수 있다).
비율 ≥ 0.5이면 후보로 보고, 폰트마다 지금 분할(train/val/test/제외)과 제작사를 함께 적는다.

실행: python ml/handwriting/pq_find_composite.py
결과: ml/runs/piece_quality/composite_fonts.json
"""
import csv
import json
import random
from pathlib import Path

from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[2]
FONTS = ROOT / "datasets/handwriting_fonts/ttf"
OUT = ROOT / "ml/runs/piece_quality/composite_fonts.json"
SAMPLE = 400


def ratio(font: TTFont, rng: random.Random) -> tuple[float, int, int]:
    """(composite 비율, 조사한 음절 수, 폰트가 가진 한글 음절 수)."""
    cmap = font.getBestCmap() or {}
    have = [cp for cp in range(0xAC00, 0xD7A4) if cp in cmap]
    if not have:
        return 0.0, 0, 0
    if "glyf" not in font:
        return 0.0, 0, len(have)
    glyf = font["glyf"]
    pick = rng.sample(have, min(SAMPLE, len(have)))
    hit = 0
    for cp in pick:
        g = glyf[cmap[cp]]
        if g.isComposite() and 2 <= len(g.components) <= 3:
            hit += 1
    return hit / len(pick), len(pick), len(have)


def main() -> None:
    rng = random.Random(0)
    split = json.loads((ROOT / "ml/runs/aux_data/splits_effective.json").read_text())
    where = {f: k for k in ("train", "val", "test") for f in split[k]}
    for f in split["dropped_gongu"]:
        where[f] = "dropped"
    manifest = {f"{r['source']}/{r['page_id']}": r for r in csv.DictReader(open(ROOT / "datasets/handwriting_fonts/manifest.csv"))}
    rows, errors = [], []
    paths = sorted(FONTS.glob("*.ttf"))
    for n, path in enumerate(paths, 1):
        fid = path.stem.replace("__", "/")
        try:
            r, m, have = ratio(TTFont(str(path), lazy=True), rng)
        except Exception as e:  # 깨진 폰트는 목록에 남기고 계속한다
            errors.append({"font": fid, "reason": repr(e)})
            continue
        rows.append({"font": fid, "composite_ratio": round(r, 3), "sampled": m, "hangul_glyphs": have,
                     "split": where.get(fid, "none"), "maker": manifest.get(fid, {}).get("maker", "")})
        if n % 100 == 0:
            print(f"{n}/{len(paths)}", flush=True)
    OUT.write_text(json.dumps({"fonts": rows, "errors": errors}, ensure_ascii=False, indent=1), encoding="utf-8")
    cand = [r for r in rows if r["composite_ratio"] >= 0.5]
    print(f"폰트 {len(rows)}종 조사, 오류 {len(errors)}종, composite 비율 ≥0.5인 후보 {len(cand)}종")
    for r in sorted(cand, key=lambda r: (r["split"], -r["composite_ratio"])):
        print(f"  {r['split']:8s} {r['font']:38s} 비율 {r['composite_ratio']:.2f} 한글 {r['hangul_glyphs']:5d}자 제작사 {r['maker']}")


if __name__ == "__main__":
    main()
