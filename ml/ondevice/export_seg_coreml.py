"""분할 모델(pq_seg_train.UNet)을 Core ML(mlprogram)로 변환한다(iOS 기기 안 생성용, `export_seg_litert.py`의 짝).

    uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<2.3' --with 'torch==2.7.0' --with torchvision \
        --with coremltools python ml/ondevice/export_seg_coreml.py [모델 폴더] [출력 폴더]

입력 [1,4,128,128] → 출력 [1,3,128,128] 로짓. 앱은 한 장씩 부른다.
Mac에서 CPU 전용으로 PyTorch와 비교한다(IoU 통과선 0.99, LiteRT 판과 같은 기준).
"""
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import coremltools as ct  # noqa: E402
import pq_seg_train as st  # noqa: E402


def main() -> None:
    mdir = Path(sys.argv[1]) if len(sys.argv) > 1 else st.SEG / "model2"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "ml/runs/ondevice/coreml"
    out.mkdir(parents=True, exist_ok=True)
    model = st.UNet()
    model.load_state_dict(torch.load(mdir / "best.pt", map_location="cpu"))
    model.eval()
    sample = torch.zeros(1, 4, 128, 128)
    traced = torch.jit.trace(model, sample, check_trace=False)
    ml = ct.convert(traced, inputs=[ct.TensorType(name="x", shape=(1, 4, 128, 128))], outputs=[ct.TensorType(name="out")],
                    convert_to="mlprogram", compute_precision=ct.precision.FLOAT16, compute_units=ct.ComputeUnit.CPU_ONLY,
                    minimum_deployment_target=ct.target.iOS17)
    path = out / "SegUnet.mlpackage"
    ml.save(str(path))
    print(f"SegUnet: {sum(f.stat().st_size for f in path.rglob('*') if f.is_file()) / 1e6:.1f} MB")
    ml = ct.models.MLModel(str(path), compute_units=ct.ComputeUnit.CPU_ONLY)

    ink, reg, *_ = st.load("test")
    rng = np.random.RandomState(0)
    idx = rng.choice(len(ink), 200, replace=False)
    inter = union = 0
    for i in idx:
        x = torch.cat([ink[i:i + 1], reg[i:i + 1]], 1)
        with torch.no_grad():
            ref = model(x)
        got = torch.from_numpy(np.asarray(ml.predict({"x": x.numpy()})["out"]))
        a = (torch.sigmoid(ref) > 0.5) & (ink[i:i + 1] > 0.5)
        b = (torch.sigmoid(got) > 0.5) & (ink[i:i + 1] > 0.5)
        inter += int((a & b).sum())
        union += int((a | b).sum())
    iou = inter / max(union, 1)
    print(f"SegUnet: 시험 200장 PyTorch 대비 IoU {iou:.4f} ({'통과' if iou >= 0.99 else '실패: 0.99 미만'})")


if __name__ == "__main__":
    main()
