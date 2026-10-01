"""분할 모델(pq_seg_train.UNet)을 LiteRT(.tflite)로 변환하고 시험 세트에서 PyTorch와 비교한다.

    uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy>=2' --with torch --with torchvision \
        --with litert-torch python ml/ondevice/export_seg_litert.py [모델 폴더] [출력 폴더]

입력 [1,4,128,128](잉크, L·V·T 구역) → 출력 [1,3,128,128] 로짓. 이진 마스크는 앱이 sigmoid>0.5이고 잉크 위인 곳으로 만든다.
확인: 시험 세트 N장에서 (1) 로짓 차이의 최댓값, (2) 이진 마스크 픽셀 일치율과 픽셀 IoU(PyTorch 마스크 기준). 통과선은 IoU 0.99.
"""
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import pq_seg_train as st  # noqa: E402

N_CHECK = 200


def main() -> None:
    mdir = Path(sys.argv[1]) if len(sys.argv) > 1 else st.SEG / "model2"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "ml/runs/ondevice"
    out.mkdir(parents=True, exist_ok=True)
    model = st.UNet()
    model.load_state_dict(torch.load(mdir / "best.pt", map_location="cpu"))
    model.eval()
    import litert_torch

    sample = (torch.zeros(1, 4, 128, 128),)
    edge = litert_torch.convert(model, sample)
    path = out / "seg_unet.tflite"
    edge.export(str(path))
    print(f"→ {path} ({path.stat().st_size / 1e6:.2f}MB)")

    ink, reg, gt, final, font = st.load("test")
    rng = np.random.RandomState(0)
    idx = rng.choice(len(ink), min(N_CHECK, len(ink)), replace=False)
    inter = union = agree = total = 0
    worst = 0.0
    for i in idx:
        x = torch.cat([ink[i:i + 1], reg[i:i + 1]], 1)
        with torch.no_grad():
            ref = model(x)
        got = torch.from_numpy(np.asarray(edge(x.numpy())))
        worst = max(worst, float((ref - got).abs().max()))
        a = (torch.sigmoid(ref) > 0.5) & (ink[i:i + 1] > 0.5)
        b = (torch.sigmoid(got) > 0.5) & (ink[i:i + 1] > 0.5)
        inter += int((a & b).sum())
        union += int((a | b).sum())
        agree += int((a == b).sum())
        total += a.numel()
    print(f"시험 {len(idx)}장: 로짓 최대 차이 {worst:.4f}, 마스크 픽셀 일치 {agree / total:.5f}, PyTorch 대비 IoU {inter / max(union, 1):.4f}")
    print("통과" if inter / max(union, 1) >= 0.99 else "실패: IoU 0.99 미만")


if __name__ == "__main__":
    main()
