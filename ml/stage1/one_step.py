"""1단계 진단: DM-Font 학습 1회를 단계별로 나눠 시간을 잰다.

    cd ml/runs/stage1 && PYTORCH_ENABLE_MPS_FALLBACK=1 uv run --no-project -p 3.11 \
        --with 'pillow<10' --with 'numpy<1.24' --with torch --with torchvision --with h5py \
        --with fonttools --with sconf --with tensorboardX --with fire --with tqdm \
        python ../../stage1/one_step.py [cpu|mps|cuda] [반복=3]

배치는 환경변수 BS로 바꾼다(기본 12, cfgs/kor.yaml). CUDA에서는 GPU 최대 메모리도 찍는다.

trainer.py의 한 반복과 같은 순서로 부르되, 단계마다 GPU 작업이 끝나기를 기다린 뒤 시각을 찍는다.
첫 반복은 MPS 커널 준비가 섞이므로 반복마다 따로 보여 준다.
"""

import functools
import os
import sys
import time
from pathlib import Path

import torch
import torch.optim as optim
from torchvision import transforms

ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / "ml/vendor/dmfont"
STAGE0 = ROOT / "ml/runs/stage0"
sys.path.insert(0, str(VENDOR))

DEVICE = torch.device(sys.argv[1] if len(sys.argv) > 1 else "mps")
REPEAT = int(sys.argv[2]) if len(sys.argv) > 2 else 3
torch.Tensor.cuda = lambda self, *a, **k: self.to(DEVICE)
torch.nn.Module.cuda = lambda self, *a, **k: self.to(DEVICE)

from sconf import Config  # noqa: E402

import train  # noqa: E402
from models import AuxClassifier, Discriminator, MACore  # noqa: E402
from models.modules import weights_init  # noqa: E402
from trainer import Trainer  # noqa: E402


def sync() -> None:
    if DEVICE.type == "mps":
        torch.mps.synchronize()
    elif DEVICE.type == "cuda":
        torch.cuda.synchronize()


class Clock:
    def __init__(self) -> None:
        sync()
        self.t = time.time()
        self.rows = []

    def __call__(self, name: str) -> None:
        sync()
        now = time.time()
        self.rows.append((name, now - self.t))
        self.t = now


def main() -> None:
    cfg = Config(str(VENDOR / "cfgs/kor.yaml"))
    cfg["data_dir"] = STAGE0 / "hdf5"
    cfg["data_meta"] = str(STAGE0 / "kor_split_75.json")
    cfg["n_workers"] = 0
    cfg["batch_size"] = int(os.environ.get("BS", cfg["batch_size"]))
    content_font, n_comp_types, n_comps = train.setup_language_dependent(cfg)
    transform = transforms.Compose([transforms.ToTensor(), transforms.Normalize([0.5], [0.5])])
    data, meta = train.setup_data(cfg, transform)
    dset, loader = train.get_dset_loader(
        data, meta["train"]["fonts"], meta["train"]["chars"], transform, True, cfg, content_font=content_font
    )

    gen = MACore(1, cfg["C"], 1, **cfg["g_args"], n_comps=n_comps, n_comp_types=n_comp_types, language="kor")
    gen.cuda().apply(weights_init(cfg["init"]))
    disc = Discriminator(cfg["C"], dset.n_fonts, dset.n_chars, **cfg["d_args"])
    disc.cuda().apply(weights_init(cfg["init"]))
    aux_clf = AuxClassifier(gen.mem_shape[0], n_comps, **cfg["ac_args"])
    aux_clf.cuda().apply(weights_init(cfg["init"]))
    g_optim = optim.Adam(gen.parameters(), lr=cfg["g_lr"], betas=cfg["adam_betas"])
    d_optim = optim.Adam(disc.parameters(), lr=cfg["d_lr"], betas=cfg["adam_betas"])
    ac_optim = optim.Adam(aux_clf.parameters(), lr=cfg["g_lr"], betas=cfg["adam_betas"])

    class NullLog:
        info = warning = staticmethod(lambda *a, **k: None)

    tr = Trainer(gen, disc, g_optim, d_optim, aux_clf, ac_optim, None, NullLog(), None, cfg)
    it = iter(loader)
    for rep in range(REPEAT):
        c = Clock()
        (style_ids, _, style_comp_ids, style_imgs, trg_ids, trg_char_ids, trg_comp_ids, trg_imgs,
         *_) = next(it)
        c("데이터 읽기")
        style_ids, style_comp_ids, style_imgs = style_ids.cuda(), style_comp_ids.cuda(), style_imgs.cuda()
        trg_ids, trg_char_ids, trg_comp_ids, trg_imgs = (
            trg_ids.cuda(), trg_char_ids.cuda(), trg_comp_ids.cuda(), trg_imgs.cuda())
        c("GPU로 옮기기")
        comp_feats = gen.encode_write(style_ids, style_comp_ids, style_imgs)
        c("G 인코더(참고 글자)")
        out = gen.read_decode(trg_ids, trg_comp_ids)
        c("G 디코더")
        real, real_font, real_char, real_feats = disc(trg_imgs, trg_ids, trg_char_ids, out_feats=True)
        fake, fake_font, fake_char = disc(out.detach(), trg_ids, trg_char_ids)
        tr.add_gan_d_loss(real, real_font, real_char, fake, fake_font, fake_char)
        c("D 순전파")
        d_optim.zero_grad()
        tr.d_backward()
        c("D 역전파")
        d_optim.step()
        c("D 갱신")
        fake, fake_font, fake_char, fake_feats = disc(out, trg_ids, trg_char_ids, out_feats=True)
        tr.add_gan_g_loss(real, real_font, real_char, fake, fake_font, fake_char)
        tr.add_fm_loss(real_feats, fake_feats)
        tr.add_pixel_loss(out, trg_imgs)
        c("G 손실(D 통과)")
        g_optim.zero_grad()
        tr.add_ac_losses_and_update_stats(comp_feats, style_comp_ids, out, trg_comp_ids, _Stats())
        c("AC 순전파")
        ac_optim.zero_grad()
        tr.ac_backward(retain_graph=True)
        c("AC 역전파")
        ac_optim.step()
        tr.g_backward()
        c("G 역전파")
        g_optim.step()
        c("G 갱신")
        tr.clear_losses()
        tr.accum_g()
        c("EMA")
        total = sum(t for _, t in c.rows)
        print(f"\n[{DEVICE} 반복 {rep + 1}] 합계 {total:.2f}초 · 참고 이미지 {style_imgs.shape[0]}장 · 목표 {trg_imgs.shape[0]}장")
        for name, t in c.rows:
            print(f"  {name:<16} {t:7.3f}초  {'#' * int(40 * t / total)}")
        if DEVICE.type == "cuda":
            print(f"  GPU 최대 메모리 {torch.cuda.max_memory_allocated() / 2**30:.2f}GB"
                  f" (예약 {torch.cuda.max_memory_reserved() / 2**30:.2f}GB)")


class _Stats:
    """trainer의 AverageMeters 대신 쓰는 빈 통계."""
    def __getattr__(self, name):
        return self

    def update(self, *a, **k):
        pass


if __name__ == "__main__":
    main()
