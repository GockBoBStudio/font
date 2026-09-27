"""1단계: DM-Font 공개 학습 코드를 이 Mac(MPS)에서 N회 돌려 학습 시간을 잰다.

    cd ml/runs/stage1 && PYTORCH_ENABLE_MPS_FALLBACK=1 uv run --no-project -p 3.11 \
        --with 'pillow<10' --with 'numpy<1.24' --with torch --with torchvision --with h5py \
        --with fonttools --with sconf --with tensorboardX --with fire --with tqdm \
        python ../../stage1/train_time.py [반복 수=1000] [n_workers=2] [기록 간격=100]

- 데이터는 0단계가 만든 hdf5(ml/runs/stage0/hdf5, DM 분할 75종)를 쓴다.
- CUDA 호출만 MPS로 돌린다(ml/stage0/eval.py와 같은 방식). 설정은 cfgs/kor.yaml 그대로이고,
  검증·저장은 끈다(val_freq > 반복 수). 기록 간격마다 로그 시각으로 속도를 잰다.
- 로그·텐서보드 기록은 현재 폴더의 logs/, runs/에 쌓인다.
"""

import functools
import sys
import time
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / "ml/vendor/dmfont"
STAGE0 = ROOT / "ml/runs/stage0"
sys.path.insert(0, str(VENDOR))

DEVICE = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
torch.Tensor.cuda = lambda self, *a, **k: self.to(DEVICE)
torch.nn.Module.cuda = lambda self, *a, **k: self.to(DEVICE)
torch.load = functools.partial(torch.load, map_location="cpu", weights_only=False)

import train  # noqa: E402
import trainer  # noqa: E402

PRINT_FREQ = int(sys.argv[3]) if len(sys.argv) > 3 else 100


def timed(train_fn):
    """기록 간격마다 걸린 시간을 찍는다(처음 두 구간은 MPS 커널 준비가 섞여 뺀다)."""
    marks = []
    orig_log = trainer.Trainer.log

    def log(self, *a, **k):
        torch.mps.synchronize() if DEVICE.type == "mps" else None
        marks.append((self.step, time.time()))
        if len(marks) > 1:
            (s0, t0), (s1, t1) = marks[-2], marks[-1]
            self.logger.info(f"[time] step {s1}: {(t1 - t0) / (s1 - s0):.3f} s/it")
        return orig_log(self, *a, **k)

    trainer.Trainer.log = log

    @functools.wraps(train_fn)
    def run(self, loader, st_step=1, val=None):
        marks.append((st_step - 1, time.time()))
        train_fn(self, loader, st_step, val)
        steady = [m for m in marks if m[0] >= 2 * PRINT_FREQ]
        if len(steady) >= 2:
            (s0, t0), (s1, t1) = steady[0], steady[-1]
            per = (t1 - t0) / (s1 - s0)
            self.logger.info(f"[time] 안정 구간 {s0}~{s1}: {per:.3f} s/it → 20만 회 {per * 200000 / 3600:.1f}시간")

    return run


def main() -> None:
    iters = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    cfg = Path("stage1.yaml")
    cfg.write_text(
        f"data_dir: {STAGE0 / 'hdf5'}\n"
        f"data_meta: {STAGE0 / 'kor_split_75.json'}\n"
        f"max_iter: {iters}\n"
        f"n_workers: {workers}\n"
        f"print_freq: {PRINT_FREQ}\n"
        f"val_freq: {iters * 10}\n"
        f"save_freq: {iters * 10}\n",
        encoding="utf-8",
    )
    trainer.Trainer.train = timed(trainer.Trainer.train)
    sys.argv = ["train.py", f"time{iters}_w{workers}", str(VENDOR / "cfgs/kor.yaml"), str(cfg)]
    train.main()


if __name__ == "__main__":
    main()
