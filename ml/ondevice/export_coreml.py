"""LiteRT와 같은 모델·같은 패치로 Core ML(mlprogram) 모델을 만든다(iOS 기기 안 생성용, 앱이 쓰는 둘만).

    uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<2.3' --with 'torch==2.7.0' --with torchvision \
        --with coremltools --with fonttools --with sconf --with tqdm --with h5py --with fire --with litert-torch \
        python ml/ondevice/export_coreml.py

- `DmEncoder32.mlpackage`: 이미지 [1,1,128,128] → feat [1,3,256,16,16], skip [1,3,128,32,32]. fp32 계산(fp16 변환은 값이 NaN이 된다).
  `compact_rel_pos`로 134MB 상수가 굳지 않게 했다.
- `DmDecoderPlain.mlpackage`: comp [32,3,256,16,16], skip [32,3,128,32,32] → [32,1,128,128]. fp16 계산(Neural Engine). 패치 없는 디코더라 입력 배율은 1이다.
  iPad Air(M2) 실측으로 fp16-safe 디코더·fp32 디코더·LiteRT Metal보다 빠르고 글자는 fp32와 SSIM 0.9996이었다(`apps/ios_bench`).
- 결과는 ml/runs/ondevice/coreml/ (버전 관리 제외). 변환 뒤 PyTorch 대비 차이를 Mac CPU로 잰다.
  Mac의 GPU(MPSGraph) 실행은 이 모델에서 죽으므로 CPU 전용으로 읽는다(기기 속도는 iPad에서 잰다).
"""

import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/ondevice"))
import coremltools as ct  # noqa: E402
import export_litert as xl  # noqa: E402

ex, dm = xl.ex, xl.dm
BATCH, IN_SCALE = xl.BATCH, xl.IN_SCALE
OUT = ex.OUT / "coreml"


def compact_rel_pos_const():
    """`export_litert.compact_rel_pos`와 같은 계산. gather 인덱스를 그래프 밖(numpy)에서 정수 상수로 만든다.
    Core ML 변환기는 그래프 안에서 만든 인덱스를 fp32로 바꿔 gather가 거부한다."""
    from models.modules.self_attention import RelativePositionalEmbedding2d

    def forward(self, query):
        assert not self.down_kv
        H, W = self.H, self.W
        B, n_heads, _, HW = query.shape
        qw = torch.einsum("bhci,rc->bhir", query, self.w_emb.weight)
        qh = torch.einsum("bhci,rc->bhir", query, self.h_emb.weight)
        i = np.arange(HW)
        idx_x = torch.from_numpy((np.arange(W)[None, :] - (i % W)[:, None] + W - 1).astype(np.int32)).long()
        idx_y = torch.from_numpy((np.arange(H)[None, :] - (i // W)[:, None] + H - 1).astype(np.int32)).long()
        ax = torch.gather(qw, 3, idx_x.expand(B, n_heads, HW, W))
        ay = torch.gather(qh, 3, idx_y.expand(B, n_heads, HW, H))
        return (ay[..., :, None] + ax[..., None, :]).reshape(B, n_heads, HW, H * W)

    RelativePositionalEmbedding2d.forward = forward


def static_pool_mean():
    """`PooledInstanceNorm.mean`의 커널 크기를 파이썬 정수로 굳힌다(jit.trace가 shape를 텐서로 만들어 avg_pool2d가 거부함)."""

    def mean(x):
        n = int(x.shape[-1])
        while n > 1:
            k = min(4, n)
            x = torch.nn.functional.avg_pool2d(x, k)
            n = int(x.shape[-1])
        return x

    xl.PooledInstanceNorm.mean = staticmethod(mean)


def convert(name, model, args, in_names, precision):
    traced = torch.jit.trace(model, args, check_trace=False)
    ml = ct.convert(
        traced,
        inputs=[ct.TensorType(name=n, shape=tuple(a.shape)) for n, a in zip(in_names, args)],
        outputs=None if name == "DmEncoder32" else [ct.TensorType(name="out")],
        convert_to="mlprogram",
        compute_precision=precision,
        compute_units=ct.ComputeUnit.CPU_ONLY,
        minimum_deployment_target=ct.target.iOS17,
    )
    path = OUT / f"{name}.mlpackage"
    ml.save(str(path))
    print(f"{name}: {sum(f.stat().st_size for f in path.rglob('*') if f.is_file()) / 1e6:.1f} MB")
    return ml


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    dm.DEVICE = torch.device("cpu")
    gen = dm.load_gen().cpu().eval()
    enc, dec = ex.Encoder(gen).eval(), ex.Decoder(gen).eval()
    refs = dm.render((ROOT / "target/handwriting/ai36.ttf").read_bytes())
    img = dm.to_tensor(refs[sorted(refs)[0]])[None]
    mem = torch.from_numpy(np.load(ex.OUT / "check_mem.npy"))
    skip_mem = torch.from_numpy(np.load(ex.OUT / "check_skip_mem.npy"))
    addr = torch.as_tensor([dm.kor.decompose(c) for c in "갑앙효없뷁가" * 6][:BATCH], dtype=torch.int32)
    addr[:, 1] += 19
    addr[:, 2] += 40
    flat = addr.long().reshape(-1)
    comp = (mem.index_select(0, flat) + dec.persistent.index_select(0, flat)).reshape(BATCH, 3, *mem.shape[1:])
    skip = skip_mem.index_select(0, flat).reshape(BATCH, 3, *skip_mem.shape[1:])

    compact_rel_pos_const()
    plain_dec = xl.Dec32(dec).eval()
    with torch.no_grad():
        ref_enc = enc(img)[0].numpy()
        ref_dec = plain_dec(comp, skip).numpy()

    # (이름, 모델, 입력, 입력 이름, 정밀도, 기준 출력)
    jobs = [
        ("DmEncoder32", enc, (img,), ["img"], ct.precision.FLOAT32, ref_enc),
        ("DmDecoderPlain", plain_dec, (comp, skip), ["comp", "skip"], ct.precision.FLOAT16, ref_dec),
    ]
    # 변환(torch 추적)을 모두 마친 뒤에 Core ML로 읽어 비교한다. 같은 프로세스에서 Core ML 예측 뒤에 추적하면 네이티브 충돌로 죽는다.
    for name, model, args, names, precision, _ in jobs:
        convert(name, model, args, names, precision)
    for name, _, args, names, precision, ref in jobs:
        # Mac의 GPU(MPSGraph) 실행이 이 모델에서 죽으므로 CPU 전용으로 읽어 계산 차이만 잰다.
        ml = ct.models.MLModel(str(OUT / f"{name}.mlpackage"), compute_units=ct.ComputeUnit.CPU_ONLY)
        got = ml.predict({n: a.numpy() for n, a in zip(names, args)})
        g = next(v for v in got.values() if v.size == ref.size) if name == "DmEncoder32" else got["out"]
        rel = np.abs(g - ref).max() / max(np.abs(ref).max(), 1e-9)
        print(f"{name}: PyTorch 대비 상대 최대 차이 {rel:.2e} (Mac Core ML CPU, {'fp32' if precision == ct.precision.FLOAT32 else 'fp16'})")


if __name__ == "__main__":
    main()
