"""라벨러(S)와 같은 표본에서 무작위로 뽑아 (AI 음절 + 빨간 빼기 조각 | 조각만)을 한 장에 모아 본다. F1은 그림 밖 표에만 적는다.

실행: python ml/handwriting/pq_sheet_s.py [개수=48] [출력.png] [시드=1]
"""
import json
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

V = Path(__file__).resolve().parents[2] / "ml/runs/piece_quality/v1"


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 48
    out = sys.argv[2] if len(sys.argv) > 2 else "sheet_s.png"
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    meta = json.loads((V / "s_items.json").read_text(encoding="utf-8"))["items"]
    z = np.load(V / "s_items.npz")
    idx = list(range(len(meta)))
    random.Random(seed).shuffle(idx)
    idx = idx[:n]
    font = ImageFont.truetype("/System/Library/Fonts/AppleSDGothicNeo.ttc", 13)
    cell, cols = 128, 6
    rows_n = (len(idx) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell, rows_n * (cell + 16)), "white")
    d = ImageDraw.Draw(sheet)
    for j, i in enumerate(idx):
        syl, piece = z["syllables"][i], z["pieces"][i]
        rgb = np.stack([syl] * 3, -1)
        rgb[syl < 128] = (170, 170, 170)
        rgb[piece] = (220, 0, 0)
        x, y = (j % cols) * cell, (j // cols) * (cell + 16)
        sheet.paste(Image.fromarray(rgb), (x, y))
        d.text((x + 2, y + cell), f"{j:02d} {meta[i]['slot']} {meta[i]['char']}", font=font, fill=(0, 0, 0))
    sheet.save(out)
    print("번호 → F1(빼기) 구간")
    for j, i in enumerate(idx):
        print(f"{j:02d}:{meta[i]['f1_sub']:.2f}", end="  ")
    print()


if __name__ == "__main__":
    main()
