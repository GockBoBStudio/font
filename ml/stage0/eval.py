"""0단계 평가: 공개 DM-Font 한국어 체크포인트를 공개 평가 코드 그대로 이 Mac(MPS)에서 돌린다.

    cd ml/runs/stage0 && PYTORCH_ENABLE_MPS_FALLBACK=1 uv run --no-project -p 3.11 \
        --with 'pillow<10' --with 'numpy<1.24' --with torch --with torchvision --with h5py \
        --with fonttools --with sconf --with tensorboardX --with fire --with tqdm \
        python ../../stage0/eval.py [--debug]

CKPT=<체크포인트> OUT=<그림 폴더 이름>을 주면 공개 체크포인트 대신 그 체크포인트를 같은 설정으로 평가한다(2단계 재학습 비교).

받은 코드(ml/vendor/dmfont)는 고치지 않는다. CUDA 호출만 이 파일에서 MPS로 돌린다.
- Tensor.cuda·Module.cuda → .to(mps)
- torch.load: CPU로 읽고, PyTorch 2.6부터 기본값이 된 weights_only를 끈다(공개 체크포인트는 dict에 숫자가 섞여 있다)
- 비교 그림(comparable_val)은 건너뛴다(아래)
평가 설정은 evaluator.py --mode eval과 같다(--deterministic). 결과 SSIM은 로그에 나온다.
"""

import functools
import os
import sys
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / "ml/vendor/dmfont"
RUN = ROOT / "ml/runs/stage0"
sys.path.insert(0, str(VENDOR))

DEVICE = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
torch.Tensor.cuda = lambda self, *a, **k: self.to(DEVICE)
torch.nn.Module.cuda = lambda self, *a, **k: self.to(DEVICE)
torch.load = functools.partial(torch.load, map_location="cpu", weights_only=False)

import evaluator  # noqa: E402

# 비교 그림은 평가 폰트 16종을 뽑는데 우리에게는 15종뿐이라 그림 크기가 맞지 않아 멈춘다. 수치와 상관없어 건너뛴다.
evaluator.Evaluator.comparable_validset_validation = lambda *a, **k: None

CFG = RUN / "stage0.yaml"


def main() -> None:
    CFG.write_text(
        f"data_dir: {RUN / 'hdf5'}\n"
        f"data_meta: {RUN / 'kor_split_75.json'}\n"
        "n_workers: 0\n",
        encoding="utf-8",
    )
    sys.argv = [
        "evaluator.py", "stage0", os.environ.get("CKPT", str(ROOT / "ml/runs/pretrained/korean-handwriting.pth")),
        str(RUN / os.environ.get("OUT", "images")),
        str(VENDOR / "cfgs/kor.yaml"), str(CFG), "--mode", "eval", "--deterministic", *sys.argv[1:],
    ]
    evaluator.eval_ckpt()


if __name__ == "__main__":
    main()
