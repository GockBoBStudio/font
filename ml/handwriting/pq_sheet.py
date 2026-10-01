"""라벨별 접촉 시트: 사람이 단 라벨이 기준대로인지 눈으로 확인한다. 빨강 = 조각, 회색 = 나머지 잉크.

실행: python ml/handwriting/pq_sheet.py <라벨> [개수] [출력.png]   예: pq_sheet.py "생성 오류" 24 /tmp/x.png
"""
import json
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

V = Path(__file__).resolve().parents[2] / "ml/runs/piece_quality/v1"


def main() -> None:
    label, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 24
    out = sys.argv[3] if len(sys.argv) > 3 else "sheet.png"
    lab = {i["id"]: i["label"] for i in json.loads((V / "labels.json").read_text(encoding="utf-8"))}
    data = {}
    for w in ("v1", "v2"):
        meta = json.loads((V / f"{w}_items.json").read_text(encoding="utf-8"))["items"]
        z = np.load(V / f"{w}_items.npz")
        for i, it in enumerate(meta):
            data[it["id"]] = (it, z["syllables"][i], z["pieces"][i])
    ids = [k for k, v in lab.items() if v == label and k.startswith("v1")]
    random.Random(1).shuffle(ids)
    ids = ids[:n]
    font = ImageFont.truetype("/System/Library/Fonts/AppleSDGothicNeo.ttc", 14)
    cell, cols = 128, 6
    sheet = Image.new("RGB", (cols * cell, ((len(ids) + cols - 1) // cols) * (cell + 18)), "white")
    draw = ImageDraw.Draw(sheet)
    for j, k in enumerate(ids):
        it, syl, piece = data[k]
        rgb = np.stack([syl] * 3, -1)
        rgb[syl < 128] = (170, 170, 170)
        rgb[piece] = (220, 0, 0)
        x, y = (j % cols) * cell, (j // cols) * (cell + 18)
        sheet.paste(Image.fromarray(rgb), (x, y))
        draw.text((x + 2, y + cell), it["slot"].split("(")[0] + " " + it["char"], font=font, fill=(0, 0, 0))
    sheet.save(out)
    print(label, len(ids), out)


if __name__ == "__main__":
    main()
