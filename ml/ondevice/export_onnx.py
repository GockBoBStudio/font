"""공개 DM-Font 생성기를 기기용 ONNX 두 개로 나눈다(TODO 0단계 「기기 안 생성」 확인).

    uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' --with torch --with torchvision --with onnx \
        --with onnxruntime --with fonttools --with sconf --with tqdm --with h5py --with fire \
        python ml/ondevice/export_onnx.py [--fp16]

- `dm_encoder.onnx`: 참고 이미지 [1,1,128,128](−1..1) → 자리별 특징 `feat` [1,3,256,16,16]와 건너뛰기 특징 `skip` [1,3,128,32,32].
  배치는 1로 고정한다(주의 블록 안의 모양 계산이 추적 때 배치 크기로 굳는다). 참고 글자마다 한 번씩 부른다.
- `dm_decoder.onnx`: 메모리 표 `mem` [68,256,16,16], `skip_mem` [68,...], 자모 주소 `addr` [B,3](초 0–18, 중 19–39, 종 40–67)
  → 글자 [B,1,128,128](−1..1).
- 동적 메모리(주소별 특징 평균)는 모델 밖, 앱이 한다: 참고 글자마다 3자리 특징을 그 주소에 더하고 개수로 나눈다.
  영속 메모리(주소별 학습된 편향 + hypernet)는 입력과 무관해 미리 계산해 디코더에 상수로 넣는다.
- 결과: ml/runs/ondevice/ (버전 관리 제외), 같은 입력으로 PyTorch와 출력 차이를 잰다.
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import dmfont_try as dm  # noqa: E402

OUT = ROOT / "ml/runs/ondevice"


class Encoder(nn.Module):
    def __init__(self, gen):
        super().__init__()
        self.enc = gen.component_encoder

    def forward(self, img):
        feats = self.enc(img)
        return feats[-1], self.enc.filter_skips(feats)[0]


class Decoder(nn.Module):
    def __init__(self, gen):
        super().__init__()
        pm = gen.memory.persistent_memory
        with torch.no_grad():
            bias = pm.bias
            self.register_buffer("persistent", pm.hypernet(bias))  # [68, C, H, W]
        self.dec = gen.decoder

    def forward(self, mem, skip_mem, addr):
        B = addr.shape[0]
        flat = addr.reshape(-1)
        comp = mem.index_select(0, flat) + self.persistent.index_select(0, flat)
        comp = comp.reshape(B, 3, *mem.shape[1:])
        skip = skip_mem.index_select(0, flat).reshape(B, 3, *skip_mem.shape[1:])
        return self.dec(comp, [skip])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fp16", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    dm.DEVICE = torch.device("cpu")
    gen = dm.load_gen().cpu().eval()
    enc, dec = Encoder(gen).eval(), Decoder(gen).eval()

    # 확인용 입력: 사용자 36자
    refs = dm.render((ROOT / "target/handwriting/ai36.ttf").read_bytes())
    chars = sorted(refs)
    imgs = torch.stack([dm.to_tensor(refs[c]) for c in chars])
    comp_ids = torch.as_tensor([dm.kor.decompose(c) for c in chars])
    addr = comp_ids.clone()
    addr[:, 1] += 19
    addr[:, 2] += 40
    with torch.no_grad():
        feat, skip = enc(imgs)
        mem = torch.zeros(68, *feat.shape[2:])
        skip_mem = torch.zeros(68, *skip.shape[2:])
        count = torch.zeros(68)
        for b in range(len(chars)):
            for r in range(3):
                mem[addr[b, r]] += feat[b, r]
                skip_mem[addr[b, r]] += skip[b, r]
                count[addr[b, r]] += 1
        mem /= count.clamp(min=1)[:, None, None, None]
        skip_mem /= count.clamp(min=1)[:, None, None, None]
        targets = ["갑", "앙", "효", "없", "뷁", "가"]
        t_addr = torch.as_tensor([dm.kor.decompose(c) for c in targets])
        t_addr[:, 1] += 19
        t_addr[:, 2] += 40
        ours = dec(mem, skip_mem, t_addr)
        # 원래 경로와 비교
        gen.reset_dynamic_memory()
        gen.encode_write(torch.zeros(len(chars), dtype=torch.long), comp_ids, imgs, reset_dynamic_memory=False)
        ref = gen.read_decode(torch.zeros(len(targets), dtype=torch.long),
                              torch.as_tensor([dm.kor.decompose(c) for c in targets]))
    print(f"분리 경로 vs 원래 경로 최대 차이 {float((ours - ref).abs().max()):.2e}, feat {tuple(feat.shape)} skip {tuple(skip.shape)}")

    torch.onnx.export(enc, (imgs[:1],), OUT / "dm_encoder.onnx", input_names=["img"], output_names=["feat", "skip"],
                      opset_version=17, dynamo=False)
    torch.onnx.export(dec, (mem, skip_mem, t_addr), OUT / "dm_decoder.onnx", input_names=["mem", "skip_mem", "addr"],
                      output_names=["out"], dynamic_axes={"addr": {0: "B"}, "out": {0: "B"}}, opset_version=17,
                      dynamo=False)
    np.save(OUT / "check_mem.npy", mem.numpy())
    np.save(OUT / "check_skip_mem.npy", skip_mem.numpy())

    import onnxruntime as ort
    e = ort.InferenceSession(str(OUT / "dm_encoder.onnx"))
    d = ort.InferenceSession(str(OUT / "dm_decoder.onnx"))
    f2 = np.concatenate([e.run(None, {"img": imgs[i:i + 1].numpy()})[0] for i in range(len(chars))])
    o2 = d.run(None, {"mem": mem.numpy(), "skip_mem": skip_mem.numpy(), "addr": t_addr.numpy()})[0]
    # 디코더 배치가 추적 때(6)와 달라도 되는지
    many = t_addr.repeat(11, 1)[:64]
    o3 = d.run(None, {"mem": mem.numpy(), "skip_mem": skip_mem.numpy(), "addr": many.numpy()})[0]
    rel = np.abs(f2 - feat.numpy()).max() / np.abs(feat.numpy()).max()
    print(f"ONNX vs PyTorch: 인코더 상대 {rel:.1e}(특징 최대 {np.abs(feat.numpy()).max():.0f}), 디코더 {np.abs(o2 - ours.numpy()).max():.2e}, "
          f"디코더 배치 64 {np.abs(o3[:6] - o2).max():.2e}")
    for f in ("dm_encoder.onnx", "dm_decoder.onnx"):
        print(f, f"{(OUT / f).stat().st_size / 1e6:.1f} MB")
    dm.grid([[dm.to_image(torch.from_numpy(o)) for o in o2], [dm.to_image(o) for o in ref]]).save(OUT / "check.png")


if __name__ == "__main__":
    main()
