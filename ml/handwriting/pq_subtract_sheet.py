"""빼기 조각 접촉 시트: F1 구간별로 뽑아 (AI 음절 | 지금 규칙 조각 | 빼기 조각 | 참조 ㅇ 음절)을 나란히 본다.

빨강 = 조각, 회색 = 나머지 잉크. F1은 폰트가 실제로 쓴 부품과의 겹침이라 낮다고 해서 조각이 틀린 것은 아니다
(AI가 초성을 다른 굵기·크기로 그렸을 수 있다). 눈으로 「쓸 만한 초성 조각인가」를 본다.

실행: python ml/handwriting/pq_subtract_sheet.py <low|mid|high> [개수=12]   → /tmp가 아니라 인자 3번째 경로에 저장
"""
import json
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

D = Path(__file__).resolve().parents[2] / "ml/runs/piece_quality/subtract"
BANDS = {"low": (0.0, 0.5), "mid": (0.5, 0.75), "high": (0.75, 1.01)}


def tile(syl: np.ndarray, piece: np.ndarray) -> Image.Image:
    rgb = np.stack([syl] * 3, -1)
    rgb[syl < 128] = (170, 170, 170)
    rgb[piece.astype(bool)] = (220, 0, 0)
    return Image.fromarray(rgb)


def main() -> None:
    band, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 12
    out = sys.argv[3] if len(sys.argv) > 3 else f"sheet_{band}.png"
    rows = json.loads((D / "ai_rows.json").read_text(encoding="utf-8"))
    z = np.load(D / "ai_sheet_imgs.npz")
    lo, hi = BANDS[band]
    idx = [i for i, r in enumerate(rows) if lo <= r["f1_sub"] < hi]
    random.Random(1).shuffle(idx)
    idx = idx[:n]
    font = ImageFont.truetype("/System/Library/Fonts/AppleSDGothicNeo.ttc", 13)
    cell = 128
    sheet = Image.new("RGB", (4 * cell + 30, len(idx) * (cell + 16)), "white")
    d = ImageDraw.Draw(sheet)
    for j, i in enumerate(idx):
        y = j * (cell + 16)
        sheet.paste(tile(z["syl"][i], z["rule"][i]), (0, y))
        sheet.paste(tile(z["syl"][i], z["sub"][i]), (cell + 10, y))
        sheet.paste(tile(z["ref"][i], np.zeros_like(z["rule"][i])), (2 * cell + 20, y))
        r = rows[i]
        d.text((0, y + cell), f"{r['cho']}+{r['vowel']} {r['char']}  규칙 F1 {r['f1_rule']:.2f}", font=font, fill=(0, 0, 0))
        d.text((cell + 10, y + cell), f"빼기 F1 {r['f1_sub']:.2f}", font=font, fill=(0, 0, 0))
        d.text((2 * cell + 20, y + cell), "참조(ㅇ)", font=font, fill=(90, 90, 90))
    sheet.save(out)
    print(band, len(idx), "장 →", out, f"(구간 전체 {len([r for r in rows if lo <= r['f1_sub'] < hi])}개 / {len(rows)}개)")


if __name__ == "__main__":
    main()
