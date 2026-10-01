"""시험 폰트 하나에서 IoU가 낮은 글자를 골라 (전체 | 정답 L V T | 예측 L V T) 줄로 그린다.

실행: python ml/handwriting/pq_seg_cmp.py <폰트 id> [모델 폴더] [출력.png]
"""
import sys
from pathlib import Path

import numpy as np
import torch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_seg_eval as ev  # noqa: E402
import pq_seg_train as st  # noqa: E402


def main() -> None:
    fid = sys.argv[1]
    mdir = Path(sys.argv[2]) if len(sys.argv) > 2 else st.SEG / "model"
    out = sys.argv[3] if len(sys.argv) > 3 else str(mdir / "cmp.png")
    model = st.UNet().to(st.DEV)
    model.load_state_dict(torch.load(mdir / "best.pt", map_location=st.DEV))
    model.eval()
    ink, reg, gt, final, font = st.load("test")
    s = np.where(font == fid)[0][:400]
    ink, reg, gt = ink[s], reg[s], gt[s]
    pred = ev.run(model, ink, reg)
    g = (gt > 0.5) & (ink > 0.5)
    score = ((pred & g).sum((2, 3)) / ((pred | g).sum((2, 3)).clamp(min=1))).mean(1)
    pick = score.argsort()[:5].tolist() + score.argsort()[len(s) // 2:len(s) // 2 + 3].tolist()
    colors = ((220, 0, 0), (0, 90, 220), (0, 150, 0))
    rows = []
    for i in pick:
        base = (255 - ink[i, 0].numpy() * 255).astype(np.uint8)
        tiles = [np.stack([base] * 3, -1)]
        for m in (g[i], pred[i]):
            for k in range(3):
                rgb = np.stack([base] * 3, -1)
                rgb[base < 128] = (190, 190, 190)
                rgb[m[k].numpy()] = colors[k]
                tiles.append(rgb)
        rows.append(np.concatenate(tiles, 1))
    Image.fromarray(np.concatenate(rows, 0)).save(out)
    print(fid, "선택 점수", [f"{score[i]:.2f}" for i in pick], "→", out)


if __name__ == "__main__":
    main()
