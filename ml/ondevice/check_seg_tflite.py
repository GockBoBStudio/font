"""저장된 seg_unet.tflite 파일을 인터프리터로 따로 읽어 PyTorch와 비교한다(변환 객체를 거치지 않는 독립 확인).

    uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy>=2' --with torch --with ai-edge-litert \
        python ml/ondevice/check_seg_tflite.py [모델 폴더]
"""
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import pq_seg_train as st  # noqa: E402


def main() -> None:
    mdir = Path(sys.argv[1]) if len(sys.argv) > 1 else st.SEG / "model2"
    model = st.UNet()
    model.load_state_dict(torch.load(mdir / "best.pt", map_location="cpu"))
    model.eval()
    from ai_edge_litert.interpreter import Interpreter

    it = Interpreter(model_path=str(ROOT / "ml/runs/ondevice/seg_unet.tflite"))
    it.allocate_tensors()
    inp, outp = it.get_input_details()[0], it.get_output_details()[0]
    print("입력", inp["shape"], inp["dtype"].__name__, "출력", outp["shape"])
    ink, reg, gt, final, font = st.load("test")
    idx = np.random.RandomState(1).choice(len(ink), 100, replace=False)
    inter = union = 0
    worst = 0.0
    for i in idx:
        x = torch.cat([ink[i:i + 1], reg[i:i + 1]], 1)
        with torch.no_grad():
            ref = model(x)
        it.set_tensor(inp["index"], x.numpy().astype(np.float32))
        it.invoke()
        got = torch.from_numpy(it.get_tensor(outp["index"]).copy())
        worst = max(worst, float((ref - got).abs().max()))
        a = (torch.sigmoid(ref) > 0.5) & (ink[i:i + 1] > 0.5)
        b = (torch.sigmoid(got) > 0.5) & (ink[i:i + 1] > 0.5)
        inter += int((a & b).sum())
        union += int((a | b).sum())
    print(f"독립 인터프리터 {len(idx)}장: 로짓 최대 차이 {worst:.2e}, 마스크 IoU {inter / max(union, 1):.5f}")
    print("통과" if inter / max(union, 1) >= 0.99 else "실패")


if __name__ == "__main__":
    main()
