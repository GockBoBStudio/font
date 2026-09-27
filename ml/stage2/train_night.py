"""2단계: DM-Font를 DM 분할로 처음부터 학습한다. 끊겨도 마지막 체크포인트에서 이어 간다.

이 Mac(MPS, 밤마다 마감 시각까지):
    cd ml/runs/stage2 && caffeinate -i uv run --no-project -p 3.11 \
        --with 'pillow<10' --with 'numpy<1.24' --with torch --with torchvision --with h5py \
        --with fonttools --with sconf --with tensorboardX --with fire --with tqdm \
        python ../../stage2/train_night.py 08:00
RunPod(CUDA, 끝까지): ml/stage2/pod.sh 가 이 파일을 `none`으로 부른다.

- 데이터는 0단계 hdf5(ml/runs/stage0/hdf5, 어비 학습 60·평가 15종), 설정은 cfgs/kor.yaml(20만 회).
  배치는 CUDA 12(공개 설정), MPS 6이다(아래 BATCH).
- checkpoints/*/last.pth 중 가장 최근 것이 있으면 거기서 이어 간다.
- 마감 시각이 지나면 그 반복을 마치고 저장한 뒤 끝낸다(`none`이면 마감 없음).
  1,000회마다 검증(세트마다 10배치)하고 last.pth를 저장한다. CUDA에서는 2만 회마다 따로도 남긴다.

받은 코드(ml/vendor/dmfont)는 고치지 않고 이 파일에서만 바꾼다.
- CUDA가 없으면 CUDA 호출을 MPS로 돌린다(ml/stage0/eval.py와 같다)
- numpy 1.24에서 없어진 np.int를 되살린다(data_utils.py가 쓴다. Python 3.12용 numpy 1.23은 없다)
- 이어 학습 때 EMA 생성기도 되살린다. 공개 코드의 load_checkpoint는 EMA를 읽지 않고,
  Trainer가 현재 생성기를 복사해 EMA를 새로 만든다. 평가는 EMA로 하므로 밤마다 초기화되면 안 된다.
- 시드를 이어 가는 반복 번호만큼 바꾼다. 공개 코드는 매번 같은 시드로 시작해, 그대로 두면
  밤마다 같은 순서의 배치를 처음부터 다시 본다.
- 반복마다 MPS 캐시를 비운다(accum_g 안).
- 검증 비교 그림은 평가 폰트가 16종보다 적어 멈추므로 건너뛴다(0단계와 같다).
"""

import datetime as dt
import os
import functools
import sys
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / "ml/vendor/dmfont"
STAGE0 = ROOT / "ml/runs/stage0"
sys.path.insert(0, str(VENDOR))

import numpy as np  # noqa: E402

if not hasattr(np, "int"):
    np.int = int

if torch.cuda.is_available():
    DEVICE = torch.device("cuda")
else:
    DEVICE = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    torch.Tensor.cuda = lambda self, *a, **k: self.to(DEVICE)
    torch.nn.Module.cuda = lambda self, *a, **k: self.to(DEVICE)
torch.load = functools.partial(torch.load, map_location="cpu", weights_only=False)

import evaluator  # noqa: E402
import train  # noqa: E402
import trainer  # noqa: E402

EVERY = int(os.environ.get("EVERY", 1000))  # 검증·저장 간격(예행연습 때만 줄인다)
CV_BATCHES = 10  # 검증 세트마다 배치 수(0단계에서 10배치 SSIM이 전체와 0.005 안에 들었다)
BASE_SEED = 2  # cfgs/kor.yaml
# 공개 설정은 12다. MPS에서 12는 GPU 메모리를 20GB 넘게 써서 밤새 스왑으로 느려졌다(2026-09-26 밤, 94회).
# RTX 4090에서 12는 최대 16.3GB였다(2026-09-27 측정).
BATCH = 12 if DEVICE.type == "cuda" else 6
KEEP_EVERY = 20000  # CUDA에서 last.pth 말고 따로 남기는 간격(1.3GB씩)


def deadline(hhmm: str) -> dt.datetime:
    if hhmm == "none":
        return dt.datetime.max
    h, m = map(int, hhmm.split(":"))
    now = dt.datetime.now()
    end = now.replace(hour=h, minute=m, second=0, microsecond=0)
    return end if end > now else end + dt.timedelta(days=1)


def latest_ckpt() -> Path | None:
    ckpts = sorted(Path("checkpoints").glob("*/last.pth"), key=lambda p: p.stat().st_mtime)
    return ckpts[-1] if ckpts else None


def patch(end: dt.datetime, resume: Path | None) -> None:
    evaluator.Evaluator.comparable_validset_validation = lambda *a, **k: None

    orig_ev_init = evaluator.Evaluator.__init__

    def ev_init(self, *a, **k):
        orig_ev_init(self, *a, **k)
        self.n_cv_batches = CV_BATCHES

    evaluator.Evaluator.__init__ = ev_init

    orig_init = trainer.Trainer.__init__

    def init(self, *a, **k):
        orig_init(self, *a, **k)
        if resume:
            self.gen_ema.load_state_dict(torch.load(resume)["generator_ema"])
            self.logger.info(f"EMA 생성기를 {resume}에서 되살림")

    trainer.Trainer.__init__ = init

    orig_accum = trainer.Trainer.accum_g

    def accum_g(self, *a, **k):
        orig_accum(self, *a, **k)
        # MPS 드라이버가 잡아 둔 캐시가 반복마다 늘어 한도(약 25GB)를 넘으면 스왑으로 수십 배 느려진다
        if DEVICE.type == "mps":
            torch.mps.empty_cache()
        # 마감이 지나면 이번 반복을 마지막으로 한다. 저장은 공개 코드의 검증 분기가 한다.
        if dt.datetime.now() >= end and self.cfg["max_iter"] > self.step:
            self.logger.info(f"마감 {end:%m/%d %H:%M} 도달: step {self.step}에서 저장하고 끝냄")
            self.cfg["max_iter"] = self.step
            self.cfg["val_freq"] = self.step

    trainer.Trainer.accum_g = accum_g


def main() -> None:
    end = deadline(sys.argv[1] if len(sys.argv) > 1 else "08:00")
    resume = latest_ckpt()
    step = torch.load(resume)["epoch"] if resume else 0
    cfg = Path("stage2.yaml")
    cfg.write_text(
        f"data_dir: {STAGE0 / 'hdf5'}\n"
        f"data_meta: {STAGE0 / 'kor_split_75.json'}\n"
        f"n_workers: {2 if DEVICE.type == 'cuda' else 0}\n"
        f"batch_size: {BATCH}\n"
        f"seed: {BASE_SEED + step}\n"
        f"val_freq: {EVERY}\n"
        + ("save: all-last\n" f"save_freq: {KEEP_EVERY}\n" if DEVICE.type == "cuda" else "save: last\n"),
        encoding="utf-8",
    )
    patch(end, resume)
    sys.argv = ["train.py", "dm_scratch", str(VENDOR / "cfgs/kor.yaml"), str(cfg)]
    if resume:
        sys.argv += ["--resume", str(resume)]
    print(f"{DEVICE} 배치 {BATCH}, 시작 step {step + 1}, 마감 {end:%m/%d %H:%M}, 이어 받기 {resume}", flush=True)
    train.main()


if __name__ == "__main__":
    main()
