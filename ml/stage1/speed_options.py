"""1단계: MPS에서 DM-Font 학습 1회를 빠르게 하는 방법을 같은 배치로 비교한다.

    cd ml/runs/stage1 && uv run --no-project -p 3.11 \
        --with 'pillow<10' --with 'numpy<1.24' --with torch --with torchvision --with h5py \
        --with fonttools --with sconf --with tensorboardX --with fire --with tqdm \
        python ../../stage1/speed_options.py [배치=6] [옵션 ...]

옵션(없으면 전부): base sdpa nopad cl bf16 fp16 compile all base. "a+b"로 조합한다
- sdpa  : 자기 주의의 einsum·softmax를 F.scaled_dot_product_attention으로 바꾼다(수식 같음)
- nopad : ConvBlock의 ZeroPad2d + 합성곱을 합성곱 자체 padding으로 합친다(수식 같음)
- cl    : 입력·모델을 channels_last 메모리 배치로 둔다
- bf16·fp16 : torch.autocast(mps, 해당 정밀도)
- compile : 인코더·디코더·판별기 층을 torch.compile(MPS 백엔드)로 컴파일한다
- all   : sdpa + nopad (+ 결과가 좋은 것만 따로 조합해서 본다)
옵션마다 같은 시드로 모델을 새로 만들고, 같은 배치로 2회 예열 뒤 4회 평균을 잰다.
첫 반복의 손실을 base와 비교해 결과가 같은지 본다. 팬 없는 기기는 발열로 뒤로 갈수록 느려지므로 base를 끝에 한 번 더 잰다.
"""

import contextlib
import sys
import time
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F
import torch.optim as optim
from torchvision import transforms

ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / "ml/vendor/dmfont"
STAGE0 = ROOT / "ml/runs/stage0"
sys.path.insert(0, str(VENDOR))

DEVICE = torch.device("mps")
torch.Tensor.cuda = lambda self, *a, **k: self.to(DEVICE)
torch.nn.Module.cuda = lambda self, *a, **k: self.to(DEVICE)

from sconf import Config  # noqa: E402

import train  # noqa: E402
from models import AuxClassifier, Discriminator, MACore  # noqa: E402
from models.modules import blocks, self_attention  # noqa: E402
from models.modules.modules import split_dim  # noqa: E402
from models.modules import weights_init  # noqa: E402
from trainer import Trainer  # noqa: E402

ORIG_ATTN = self_attention.Attention.forward

# spectral norm의 가중치 정규화는 autocast에서 float·half 나눗셈이 섞여 MPS 커널이 없다. 이 계산만 fp32로 한다.
import sys as _s; _sn_mod = _s.modules['torch.nn.utils.spectral_norm']

_orig_sn = _sn_mod.SpectralNorm.compute_weight


def _sn_fp32(self, module, do_power_iteration):
    with torch.autocast("mps", enabled=False):
        return _orig_sn(self, module, do_power_iteration)


_sn_mod.SpectralNorm.compute_weight = _sn_fp32


def sdpa_forward(self, x, y):
    """Attention.forward와 같은 계산(down_kv는 kor.yaml에서 꺼져 있다).

    원래 식은 softmax((QK + R) * s)이고 SDPA는 softmax(QK * s + mask)라, 상대 위치 R은 mask = R * s로 넘긴다.
    """
    assert not self.down_kv
    B, C, H, W = x.shape
    query = split_dim(self.q_proj(x.flatten(2)), 1, self.n_heads)  # [B, h, c, HW]
    q = query.transpose(-1, -2)  # [B, h, HW, c]
    k = split_dim(self.k_proj(y.flatten(2)), 1, self.n_heads).transpose(-1, -2)
    v = split_dim(self.v_proj(y.flatten(2)), 1, self.n_heads).transpose(-1, -2)
    s = getattr(self, "scale", 1.0)
    mask = self.rel_pos(query) * s if hasattr(self, "rel_pos") else None
    out = F.scaled_dot_product_attention(q, k, v, attn_mask=mask, scale=s)  # [B, h, HW, c]
    return self.out(out.transpose(-1, -2).reshape(B, C, H, W))


def merge_pads(model: nn.Module) -> None:
    for m in model.modules():
        if isinstance(m, blocks.ConvBlock) and isinstance(m.pad, nn.ZeroPad2d):
            p = m.pad.padding[0]
            m.conv.padding = (p, p)
            m.pad = nn.Identity()


def sync() -> None:
    torch.mps.synchronize()


def build(cfg, dset, opts):
    torch.manual_seed(0)
    _, n_comp_types, n_comps = train.setup_language_dependent(cfg)
    gen = MACore(1, cfg["C"], 1, **cfg["g_args"], n_comps=n_comps, n_comp_types=n_comp_types, language="kor")
    gen.cuda().apply(weights_init(cfg["init"]))
    disc = Discriminator(cfg["C"], dset.n_fonts, dset.n_chars, **cfg["d_args"])
    disc.cuda().apply(weights_init(cfg["init"]))
    aux = AuxClassifier(gen.mem_shape[0], n_comps, **cfg["ac_args"])
    aux.cuda().apply(weights_init(cfg["init"]))
    if "nopad" in opts:
        for m in (gen, disc, aux):
            merge_pads(m)
    if "cl" in opts:
        for m in (gen, disc, aux):
            m.to(memory_format=torch.channels_last)
    if "compile" in opts:
        # AC 손실이 retain_graph=True로 역전파해서, 컴파일된 역전파의 버퍼 재사용(donated buffer)을 끈다
        import torch._functorch.config as fconfig
        fconfig.donated_buffer = False
        # 메모리 모듈(파이썬 dict)은 그래프를 끊으므로 인코더·디코더·판별기 층만 컴파일한다
        gen.component_encoder = torch.compile(gen.component_encoder, dynamic=True)
        gen.decoder = torch.compile(gen.decoder, dynamic=True)
        disc.feats = nn.ModuleList([torch.compile(layer, dynamic=True) for layer in disc.feats])
    g_opt = optim.Adam(gen.parameters(), lr=cfg["g_lr"], betas=cfg["adam_betas"])
    d_opt = optim.Adam(disc.parameters(), lr=cfg["d_lr"], betas=cfg["adam_betas"])
    a_opt = optim.Adam(aux.parameters(), lr=cfg["g_lr"], betas=cfg["adam_betas"])

    class NullLog:
        info = warning = staticmethod(lambda *a, **k: None)

    return Trainer(gen, disc, g_opt, d_opt, aux, a_opt, None, NullLog(), None, cfg)


class _Stats:
    def __getattr__(self, name):
        return self

    def update(self, *a, **k):
        pass


def step(tr, batch, opts) -> float:
    """trainer.Trainer.train 한 반복과 같은 순서."""
    style_ids, _, style_comp_ids, style_imgs, trg_ids, trg_char_ids, trg_comp_ids, trg_imgs, *_ = batch
    style_ids, style_comp_ids, trg_ids, trg_char_ids, trg_comp_ids = (
        t.cuda() for t in (style_ids, style_comp_ids, trg_ids, trg_char_ids, trg_comp_ids))
    fmt = torch.channels_last if "cl" in opts else torch.contiguous_format
    style_imgs = style_imgs.cuda().contiguous(memory_format=fmt)
    trg_imgs = trg_imgs.cuda().contiguous(memory_format=fmt)
    amp = contextlib.nullcontext()
    if "bf16" in opts or "fp16" in opts:
        amp = torch.autocast("mps", dtype=torch.bfloat16 if "bf16" in opts else torch.float16)
    gen, disc = tr.gen, tr.disc
    with amp:
        comp_feats = gen.encode_write(style_ids, style_comp_ids, style_imgs)
        out = gen.read_decode(trg_ids, trg_comp_ids)
        real, real_font, real_char, real_feats = disc(trg_imgs, trg_ids, trg_char_ids, out_feats=True)
        fake, fake_font, fake_char = disc(out.detach(), trg_ids, trg_char_ids)
        tr.add_gan_d_loss(real, real_font, real_char, fake, fake_font, fake_char)
    tr.d_optim.zero_grad()
    tr.d_backward()
    tr.d_optim.step()
    with amp:
        fake, fake_font, fake_char, fake_feats = disc(out, trg_ids, trg_char_ids, out_feats=True)
        tr.add_gan_g_loss(real, real_font, real_char, fake, fake_font, fake_char)
        tr.add_fm_loss(real_feats, fake_feats)
        tr.add_pixel_loss(out, trg_imgs)
        tr.g_optim.zero_grad()
        tr.add_ac_losses_and_update_stats(comp_feats, style_comp_ids, out, trg_comp_ids, _Stats())
    tr.ac_optim.zero_grad()
    tr.ac_backward(retain_graph=True)
    tr.ac_optim.step()
    tr.g_backward()
    tr.g_optim.step()
    loss = sum(v.item() for v in tr.g_losses.values())
    tr.clear_losses()
    tr.accum_g()
    torch.mps.empty_cache()
    return loss


def main() -> None:
    bs = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    runs = sys.argv[2:] or ["base", "sdpa", "nopad", "cl", "bf16", "all", "base"]
    cfg = Config(str(VENDOR / "cfgs/kor.yaml"))
    cfg["data_dir"] = STAGE0 / "hdf5"
    cfg["data_meta"] = str(STAGE0 / "kor_split_75.json")
    cfg["n_workers"] = 0
    cfg["batch_size"] = bs
    content_font, _, _ = train.setup_language_dependent(cfg)
    transform = transforms.Compose([transforms.ToTensor(), transforms.Normalize([0.5], [0.5])])
    data, meta = train.setup_data(cfg, transform)
    torch.manual_seed(0)
    dset, loader = train.get_dset_loader(
        data, meta["train"]["fonts"], meta["train"]["chars"], transform, True, cfg, content_font=content_font)
    batch = next(iter(loader))
    print(f"배치 {bs}: 참고 {batch[3].shape[0]}장 · 목표 {batch[7].shape[0]}장")

    base_loss = None
    for name in runs:
        opts = {"sdpa", "nopad"} if name == "all" else set(name.split("+"))
        self_attention.Attention.forward = sdpa_forward if "sdpa" in opts else ORIG_ATTN
        tr = build(cfg, dset, opts)
        torch.manual_seed(1)
        try:
            first = step(tr, batch, opts)
        except Exception as e:  # MPS에 커널이 없는 조합 등
            if __import__("os").environ.get("TB"):
                __import__("traceback").print_exc()
            print(f"{name:<6} 실패: {str(e).splitlines()[0][:120]}", flush=True)
            continue
        step(tr, batch, opts)
        sync()
        t = time.time()
        for _ in range(4):
            step(tr, batch, opts)
        sync()
        per = (time.time() - t) / 4
        if name == "base" and base_loss is None:
            base_loss = first
        diff = "" if base_loss is None else f" · 첫 손실 {first:.4f} (base와 차이 {first - base_loss:+.4f})"
        print(f"{name:<6} {per:6.2f}초/회{diff}", flush=True)
        del tr
        torch.mps.empty_cache()


if __name__ == "__main__":
    main()
