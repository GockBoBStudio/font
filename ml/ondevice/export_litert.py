"""공개 DM-Font 생성기를 LiteRT(.tflite) 두 개로 변환한다(범용 안드로이드 GPU 위임 시험, ML_PLAN 「기기 안 생성」).

    uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy>=2' --with torch --with torchvision \
        --with litert-torch --with fonttools --with sconf --with tqdm --with h5py --with fire \
        python ml/ondevice/export_litert.py

- `dm_encoder.tflite`: 이미지 [1,1,128,128] → feat [1,3,256,16,16], skip [1,3,128,32,32]. ONNX 판과 같은 나눔.
  상대 위치 임베딩은 펼친 표(134MB)가 상수로 굳지 않게 같은 계산으로 바꿔 변환한다(`compact_rel_pos`).
- `dm_decoder_b{N}.tflite`: comp [N,3,256,16,16](동적 메모리 평균 + 영속 메모리), skip [N,3,128,32,32] → [N,1,128,128].
  배치 N 고정(GPU 위임은 고정 모양이 안전하다). 주소로 고르기와 영속 메모리 더하기는 앱이 한다(`persistent.bin`).
- `--fp16-safe`: GPU fp16 계산용 디코더 `dm_decoder_b{N}_f16.tflite`만 만든다(`fp16_safe`, 앱이 comp를 `IN_SCALE`로 나눠 넣음).
- 확인: 같은 입력에서 PyTorch와 출력 차이.
"""

import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/ondevice"))
import export_onnx as ex  # noqa: E402

dm = ex.dm
BATCH = 32
IN_SCALE = 4.0  # fp16 디코더 입력을 앱이 나누는 값(`fp16_safe`)


def compact_rel_pos():
    """상대 위치 임베딩을 표를 펼치지 않는 같은 계산으로 바꾼다.

    원래 식은 `query · (w_emb[rel_x] + h_emb[rel_y])`이고 `rel_x`·`rel_y`가 [HW, HW] 상수라, 변환기가 조회 결과
    [1024, 1024, 32](134MB)를 상수로 굳혔다. 학습된 값은 [2W−1, C]·[2H−1, C] 두 표뿐이다. j = (jy, jx)로 나누면
    S[i, j] = q_i·h_emb[jy − iy + H − 1] + q_i·w_emb[jx − ix + W − 1]이므로, q와 두 표의 곱 [HW, 2W−1]에서 [HW, W]만큼
    고른 뒤 더해 펼친다. down_kv(영역 주의)는 인코더가 쓰지 않아 다루지 않는다.
    """
    from models.modules.self_attention import RelativePositionalEmbedding2d

    def forward(self, query):
        assert not self.down_kv
        H, W = self.H, self.W
        B, n_heads, _, HW = query.shape
        qw = torch.einsum("bhci,rc->bhir", query, self.w_emb.weight)  # [B, h, HW, 2W-1]
        qh = torch.einsum("bhci,rc->bhir", query, self.h_emb.weight)  # [B, h, HW, 2H-1]
        i = torch.arange(HW)
        idx_x = (torch.arange(W)[None, :] - (i % W)[:, None] + W - 1).expand(B, n_heads, HW, W)
        idx_y = (torch.arange(H)[None, :] - (i // W)[:, None] + H - 1).expand(B, n_heads, HW, H)
        ax = torch.gather(qw, 3, idx_x)
        ay = torch.gather(qh, 3, idx_y)
        return (ay[..., :, None] + ax[..., None, :]).reshape(B, n_heads, HW, H * W)

    original = RelativePositionalEmbedding2d.forward
    RelativePositionalEmbedding2d.forward = forward
    return original


class PooledInstanceNorm(torch.nn.Module):
    """InstanceNorm(affine 없음)을 fp16 GPU에서도 맞게 계산한다. 변환하면 평균·분산이 H×W 전체 SUM이 되는데, GPU fp16은
    128×128개를 fp16으로 더해 넘치거나 작은 항을 잃는다. 입력을 1/16로 줄이고(정규화라 결과 같음, eps도 같이 줄임)
    한 번에 4×4씩 평균 내는 풀링을 1×1이 될 때까지 거듭한다."""

    def __init__(self, eps: float, scale: float = 1 / 16):
        super().__init__()
        self.eps, self.scale = eps, scale

    @staticmethod
    def mean(x):
        while x.shape[-1] > 1:
            k = min(4, x.shape[-1])
            x = torch.nn.functional.avg_pool2d(x, k)
        return x

    def forward(self, x):
        x = x * self.scale
        c = x - self.mean(x)
        return c * torch.rsqrt(self.mean(c * c) + self.eps * self.scale ** 2)


def fp16_safe(dec: torch.nn.Module, in_scale: float = 1.0) -> torch.nn.Module:
    """디코더를 계산 결과가 같으면서 fp16 범위 안에 들도록 바꾼다(제자리).

    - 첫 1×1 합성곱(integrate) 출력은 최대 약 29만으로 fp16 최댓값을 넘는다. 바로 뒤 BatchNorm(추론 때는 채널별 곱·덧셈,
      running_var 최대 4.3×10⁸)이 13 수준으로 줄이고 이 출력은 다른 곳에 쓰이지 않으므로, BatchNorm을 합성곱에 접어 넣는다.
    - 건너뛰기 integrate 합성곱(출력 최대 약 1,500)은 이어 붙인 뒤 InstanceNorm(affine 없음)을 거쳐 채널별 크기가 사라지므로,
      1/8로 줄여 분산 계산의 제곱(1,500² > 65,504)을 fp16 안에 둔다.
    - InstanceNorm은 `PooledInstanceNorm`으로 바꾼다(GPU fp16의 큰 SUM 회피).
    - `in_scale`: 입력 comp(최대 약 4.9만)를 앱이 이 값으로 나눠 넣는다. 첫 합성곱 가중치를 그만큼 키워 결과는 같다.
    """
    d = dec.dec if hasattr(dec, "dec") else dec
    conv, bn = d.layers[0].integrate_layer.conv, d.layers[1].lefts[0].norm
    with torch.no_grad():
        k = bn.weight / torch.sqrt(bn.running_var + bn.eps)
        conv.weight.mul_(k[:, None, None, None] * in_scale)
        conv.bias.copy_((conv.bias - bn.running_mean) * k + bn.bias)
        d.layers[1].lefts[0].norm = torch.nn.Identity()
        sk = d.skip_layers[0].integrate_layer.conv
        sk.weight.div_(8)
        sk.bias.div_(8)
    for parent in list(d.modules()):
        for n, m in parent.named_children():
            if isinstance(m, torch.nn.InstanceNorm2d):
                assert not m.affine and not m.track_running_stats
                setattr(parent, n, PooledInstanceNorm(m.eps))
    return dec


def main():
    import argparse

    import litert_torch
    ap = argparse.ArgumentParser()
    ap.add_argument("--fp16-safe", action="store_true")
    safe = ap.parse_args().fp16_safe
    dm.DEVICE = torch.device("cpu")
    gen = dm.load_gen().cpu().eval()
    enc, dec = ex.Encoder(gen).eval(), ex.Decoder(gen).eval()
    probe = dm.to_tensor(dm.render((ROOT / "target/handwriting/ai36.ttf").read_bytes())["값"])[None]
    with torch.no_grad():
        before = enc(probe)[0]
        original = compact_rel_pos()
        after = enc(probe)[0]
    print(f"상대 위치 임베딩 바꾼 뒤 인코더 상대 차이 {float((after - before).abs().max() / before.abs().max()):.1e}")
    refs = dm.render((ROOT / "target/handwriting/ai36.ttf").read_bytes())
    img = dm.to_tensor(refs[sorted(refs)[0]])[None]
    mem = torch.from_numpy(np.load(ex.OUT / "check_mem.npy"))
    skip_mem = torch.from_numpy(np.load(ex.OUT / "check_skip_mem.npy"))
    addr = torch.as_tensor([dm.kor.decompose(c) for c in "갑앙효없뷁가" * 6][:BATCH], dtype=torch.int32)
    addr[:, 1] += 19
    addr[:, 2] += 40

    class Dec32(torch.nn.Module):
        """메모리 조회(주소로 고르기)는 앱이 한다. GPU 위임은 큰 표에서 고르는 연산(GATHER)과 그 뒤 모양 바꾸기를 못 올려
        283개 연산 중 20개만 GPU에 올라갔다. 여기서는 고른 특징(영속 메모리 더한 것)을 받아 합성곱 디코더만 돈다."""

        def __init__(self, d):
            super().__init__()
            self.d = d.dec

        def forward(self, comp, skip):
            return self.d(comp, [skip])

    flat = addr.long().reshape(-1)
    comp = (mem.index_select(0, flat) + dec.persistent.index_select(0, flat)).reshape(BATCH, 3, *mem.shape[1:])
    skip = skip_mem.index_select(0, flat).reshape(BATCH, 3, *skip_mem.shape[1:])
    # 앱이 comp에 더할 영속 메모리 [68,256,16,16], float32 little-endian 그대로
    (ex.OUT / "persistent.bin").write_bytes(dec.persistent.numpy().astype("<f4").tobytes())
    jobs = [("dm_encoder", enc, (img,)), (f"dm_decoder_b{BATCH}", Dec32(dec).eval(), (comp, skip))]
    if safe:
        ref = Dec32(dec).eval()
        safe_dec = Dec32(fp16_safe(ex.Decoder(dm.load_gen().cpu().eval()).eval(), IN_SCALE)).eval()
        with torch.no_grad():
            d = (safe_dec(comp / IN_SCALE, skip) - ref(comp, skip)).abs().max()
        print(f"fp16_safe 바꾼 뒤 디코더 최대 차이 {float(d):.1e}")
        jobs = [(f"dm_decoder_b{BATCH}_f16", safe_dec, (comp / IN_SCALE, skip))]
    for name, model, args in jobs:
        edge = litert_torch.convert(model, args)
        path = ex.OUT / f"{name}.tflite"
        edge.export(str(path))
        with torch.no_grad():
            ref = model(*args)
        got = edge(*args)
        ref0 = ref[0] if isinstance(ref, tuple) else ref
        got0 = got[0] if isinstance(got, (tuple, list)) else got
        diff = np.abs(np.asarray(got0) - ref0.numpy()).max() / np.abs(ref0.numpy()).max()
        print(f"{name}: {path.stat().st_size / 1e6:.1f} MB, PyTorch 대비 상대 차이 {diff:.1e}")


if __name__ == "__main__":
    main()
