"""AI 음절(V1 표본 s_items)에서 규칙 떼기(slot_split.split)와 분할 모델의 조각을 비교한다.

(음절 | 규칙 조각 빨강 | 모델 조각 파랑) 시트: 규칙이 깔끔하다고 한 것과 아니라고 한 것을 반씩 뽑는다.
표에는 규칙이 깔끔하다고 한 조각에서 두 조각이 얼마나 같은지(IoU), 깔끔하지 않다고 한 조각에서 모델이 낸 조각이 얼마나 되는지를 적는다.
사람이 보고 어느 쪽이 나은지 판정하는 용도다(정답 없음).

실행: python ml/handwriting/pq_seg_compare.py [모델 폴더=ml/runs/piece_quality/seg/model2] [장수=40] [시드=1]
"""
import json
import random
import sys
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_seg_eval as ev  # noqa: E402
import pq_seg_train as st  # noqa: E402
import slot_split as ss  # noqa: E402

ROLE = {"L": 0, "V": 1, "T": 2}


def main() -> None:
    mdir = Path(sys.argv[1]) if len(sys.argv) > 1 else st.SEG / "model2"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    model = st.UNet().to(st.DEV)
    model.load_state_dict(torch.load(mdir / "best.pt", map_location=st.DEV))
    model.eval()
    meta = json.loads((st.ROOT / "ml/runs/piece_quality/v1/s_items.json").read_text(encoding="utf-8"))["items"]
    z = np.load(st.ROOT / "ml/runs/piece_quality/v1/s_items.npz")
    recs = []
    for i, m in enumerate(meta):
        img, ch, r = z["syllables"][i], m["char"], ROLE[m["role"]]
        reg = ss.noto_regions([ch])
        if ch not in reg:
            continue
        masks = ss.role_masks(*reg[ch], img)
        if masks is None or r >= len(masks):
            continue
        clean, pieces = ss.split(img, masks)
        rg = np.zeros((3, 128, 128), np.float32)
        for k, mk in enumerate(masks):
            rg[k] = mk
        ink = torch.from_numpy((img < 128).astype(np.float32))[None, None]
        pred = ev.run(model, ink, torch.from_numpy(rg)[None])[0, r].numpy()
        rule = pieces[r]
        iou = (rule & pred).sum() / max((rule | pred).sum(), 1)
        recs.append({"i": i, "char": ch, "slot": m["slot"], "clean": bool(clean[r]), "img": img, "rule": rule,
                     "model": pred, "iou": float(iou), "model_px": int(pred.sum())})
    c = [r for r in recs if r["clean"]]
    u = [r for r in recs if not r["clean"]]
    print(f"처리 {len(recs)}개: 규칙 깔끔 {len(c)} / 아님 {len(u)}")
    print(f"규칙이 깔끔하다고 한 조각에서 규칙-모델 IoU 평균 {np.mean([r['iou'] for r in c]):.3f} "
          f"(0.9 이상 {np.mean([r['iou'] >= 0.9 for r in c]):.0%})")
    print(f"규칙이 깔끔하지 않다고 한 조각: 모델 조각 픽셀 평균 {np.mean([r['model_px'] for r in u]):.0f}, "
          f"규칙-모델 IoU 평균 {np.mean([r['iou'] for r in u]):.3f}")
    rng = random.Random(seed)
    pick = rng.sample(c, min(n // 2, len(c))) + rng.sample(u, min(n // 2, len(u)))
    rng.shuffle(pick)
    font = ImageFont.truetype("/System/Library/Fonts/AppleSDGothicNeo.ttc", 13)
    cell, cols = 128, 3
    rows_n = (len(pick) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * 3 * cell, rows_n * (cell + 16)), "white")
    d = ImageDraw.Draw(sheet)
    for j, r in enumerate(pick):
        img = r["img"]
        tiles = [np.stack([img] * 3, -1)]
        for key, col in (("rule", (220, 0, 0)), ("model", (0, 90, 220))):
            rgb = np.stack([img] * 3, -1)
            rgb[img < 128] = (190, 190, 190)
            rgb[r[key]] = col
            tiles.append(rgb)
        x, y = (j % cols) * 3 * cell, (j // cols) * (cell + 16)
        sheet.paste(Image.fromarray(np.concatenate(tiles, 1)), (x, y))
        d.text((x + 2, y + cell), f"{j:02d} {r['slot']} {r['char']}  규칙:{'깔끔' if r['clean'] else '아님'}", font=font, fill=(0, 0, 0))
    out = mdir / "compare_sheet.png"
    sheet.save(out)
    print("→", out)
    print("번호 → 규칙 판정")
    print("  ".join(f"{j:02d}:{'깔끔' if r['clean'] else '아님'}" for j, r in enumerate(pick)))


if __name__ == "__main__":
    main()
