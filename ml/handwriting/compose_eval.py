"""조합 폰트(쓴 36자 + AI 조각)를 실험 54자 정답과 나란히 비교한다(TODO 「조합 결과 폰트를 실험 54자로 평가」·「실제 글자 품질을 눈으로 확인」).

    cargo run -p font_core --release --example compose_eval -- <ai36.dmf> target/handwriting/ai ai36 \
        target/handwriting/experiment experiment target/handwriting/eval
    cargo run -p font_core --release --example build_ai_font -- <ai36.dmf> target/handwriting/eval/whole.ttf
    uv run --no-project -p 3.11 --with 'pillow<10' --with numpy python ml/handwriting/compose_eval.py target/handwriting/eval

폰트 셋: `truth.ttf`(실험 글자를 쓴 그대로), `composed.ttf`(조합 경로), `whole.ttf`(AI가 만든 음절 그림을 그대로 쓴 2,350자 경로).
정답 글자마다 두 폰트를 같은 캔버스에 그려 잉크 F1(+IoU)을 재고, 정답|조합|통째 세 칸을 이어 붙인 시트를 `sheet.png`에 쓴다.
참고 36자와 겹치는 정답 글자는 조합이 쓴 그대로를 되돌리므로 뺀다.
"""

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

CELL = 128
FONT_SIZE = 110


def render(font: ImageFont.FreeTypeFont, ch: str):
    img = Image.new("L", (CELL, CELL), 0)
    ImageDraw.Draw(img).text((CELL // 2, CELL // 2), ch, fill=255, font=font, anchor="mm")
    return img


def f1(a: np.ndarray, b: np.ndarray):
    inter = float((a & b).sum())
    total = float(a.sum() + b.sum())
    union = float((a | b).sum())
    return (2 * inter / total if total else 0.0), (inter / union if union else 0.0)


def main():
    out = Path(sys.argv[1])
    truth_chars = sorted({chr(json.loads(b)["syllable"]) for b in json.load(open(out / "truth_syllables.json"))})
    mapped = {"composed": set((out / "composed_mapped.txt").read_text()), "whole": None}
    fonts = {k: ImageFont.truetype(str(out / f"{k}.ttf"), FONT_SIZE) for k in ("truth", "composed", "whole")}
    ref = set(json.load(open(Path(__file__).resolve().parents[2] / "ml/splits/chars.json"))["ref"])
    rows, skipped = [], []
    for ch in truth_chars:
        if ch in ref:
            skipped.append(ch)
            continue
        t = render(fonts["truth"], ch)
        masks = {k: np.asarray(render(fonts[k], ch)) > 127 for k in ("composed", "whole")}
        tm = np.asarray(t) > 127
        rows.append((ch, t, {k: (f1(tm, m), render(fonts[k], ch)) for k, m in masks.items()}, ch in mapped["composed"]))

    def mean(k, i):
        return float(np.mean([r[2][k][0][i] for r in rows]))

    lines = [f"정답 {len(rows)}자(참고와 겹친 {''.join(skipped)} 제외)"]
    for k, name in (("composed", "조합(36자+AI 조각)"), ("whole", "AI 통째 음절")):
        f = [r[2][k][0][0] for r in rows]
        lines.append(f"{name}: F1 평균 {np.mean(f):.3f}, 중앙 {np.median(f):.3f}, 최소 {min(f):.3f}, IoU 평균 {mean(k, 1):.3f}")
    unmapped = [r[0] for r in rows if not r[3]]
    lines.append(f"조합에서 못 만든 글자: {''.join(unmapped) or '없음'}")
    better = sum(r[2]["composed"][0][0] > r[2]["whole"][0][0] for r in rows)
    lines.append(f"조합이 통째보다 나은 글자 {better}/{len(rows)}")
    lines.append("글자별(정답 vs 조합 F1 / 정답 vs 통째 F1): " + " ".join(
        f"{r[0]} {r[2]['composed'][0][0]:.2f}/{r[2]['whole'][0][0]:.2f}" for r in rows))
    (out / "eval_report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))

    cols = 6
    sheet = Image.new("L", (cols * 3 * CELL, ((len(rows) + cols - 1) // cols) * CELL), 255)
    for i, (ch, t, m, _) in enumerate(rows):
        x, y = (i % cols) * 3 * CELL, (i // cols) * CELL
        for j, im in enumerate((t, m["composed"][1], m["whole"][1])):
            sheet.paste(Image.eval(im, lambda v: 255 - v), (x + j * CELL, y))
    sheet.save(out / "sheet.png")
    print(f"시트: {out / 'sheet.png'} (칸: 정답 | 조합 | 통째)")


main()
