"""DM-Font 인코더·디코더의 층별 활성값 범위를 재고, 어느 층이 fp16 계산을 망가뜨리는지 찾는다(ML_PLAN 「기기 안 생성」).

    PYTORCH_ENABLE_MPS_FALLBACK=1 uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy>=2' --with torch \
        --with torchvision --with ai-edge-litert --with scikit-image --with fonttools --with sconf --with tqdm --with h5py --with fire \
        python ml/ondevice/act_ranges.py [--fonts 40] [--per-font 96]

- 입력: `compare_fp16`과 같은 폰트 고르기(사용자 36자 + 공개 폰트), 앱과 같은 계산(참고 36자 인코딩 → 주소별 평균 +
  영속 메모리 → 디코더).
- 범위: 잎 모듈(합성곱·정규화·활성화 등)마다 입력·출력의 최대 |x|, 출력 99.99% 분위수, 채널 쏠림(가장 큰 채널 최댓값 ÷
  채널 최댓값 중앙값). InstanceNorm·BatchNorm은 분산 계산에 드는 제곱의 최댓값(입력 최대²)도 적는다.
  fp16 최댓값은 65,504이고, 2¹⁴ = 16,384 이상에서는 표현 간격이 16이다.
- fp16 민감도: 디코더를 통째로 fp16(MPS)으로 돌려 fp32와 층별 출력 상대 차이·inf/nan 수를 비교한다. 이어서 `fp16_safe`로
  바꾼 디코더(`export_litert.fp16_safe`)를 fp16으로 돌려 원래 fp32와 최종 출력 차이·흑백 뒤집힘(앱과 같은 0–255 변환, 128 기준)을 잰다.
- 결과: ml/runs/ondevice/act_ranges/ ranges.csv, report.txt
"""

import argparse
import csv
import random
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/ondevice"))
import compare_fp16 as cf  # noqa: E402
from export_litert import fp16_safe  # noqa: E402

ex, dm = cf.ex, cf.dm
OUT = cf.MODELS / "act_ranges"
FP16_MAX = 65504.0
DEV = torch.device("mps" if torch.backends.mps.is_available() else "cpu")


def leaves(root: torch.nn.Module, prefix: str) -> list[tuple[str, torch.nn.Module]]:
    return [(f"{prefix}.{n}", m) for n, m in root.named_modules() if n and not list(m.children())]


class Stats:
    """모듈마다 입력·출력 최댓값을 누적한다."""

    def __init__(self):
        self.on = True
        self.rows = defaultdict(lambda: {"in_max": 0.0, "out_max": 0.0, "out_q": 0.0, "skew": 0.0, "calls": 0})

    def hook(self, name):
        def fn(mod, args, out):
            x = args[0] if args and torch.is_tensor(args[0]) else None
            y = out if torch.is_tensor(out) else None
            if not self.on or x is None or y is None:
                return
            r = self.rows[name]
            r["type"] = type(mod).__name__
            r["in_max"] = max(r["in_max"], float(x.abs().max()))
            r["out_max"] = max(r["out_max"], float(y.abs().max()))
            flat = y.detach().abs().float().flatten()
            if flat.numel() > 1_000_000:
                flat = flat[torch.randint(0, flat.numel(), (1_000_000,), device=flat.device)]
            r["out_q"] = max(r["out_q"], float(torch.quantile(flat, 0.9999)))
            if y.dim() == 4 and y.shape[1] > 1:
                ch = y.detach().abs().amax((0, 2, 3))
                live = ch[ch > 0]
                if live.numel():
                    r["skew"] = max(r["skew"], float(live.max() / live.median()))
            r["calls"] += 1
        return fn


def build(fonts: list[Path], per_font: int, seed: int):
    """폰트마다 (디코더 입력 comp, skip) 묶음을 만든다."""
    covered = set().union(*(dm.comps(c) for c in cf.REFS))
    for fi, path in enumerate(fonts):
        try:
            rendered = dm.render(path.read_bytes())
        except OSError:
            continue
        refs = {c: rendered[c] for c in cf.REFS}
        user = fi == 0
        pool = [c for c in cf.KS if (user or c in rendered) and c not in refs and dm.comps(c) <= covered]
        yield path.stem, refs, sorted(random.Random(seed + fi).sample(pool, min(per_font, len(pool))))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts", type=int, default=40)
    ap.add_argument("--per-font", type=int, default=96)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    dm.DEVICE = DEV
    gen = dm.load_gen().to(DEV).eval()
    enc, dec = ex.Encoder(gen).eval(), ex.Decoder(gen).eval()
    dec16 = ex.Decoder(dm.load_gen().to(DEV).eval()).half().eval()
    safe32 = fp16_safe(ex.Decoder(dm.load_gen().to(DEV).eval()).eval())
    safe16 = fp16_safe(ex.Decoder(dm.load_gen().to(DEV).eval()).eval()).half()
    safe_err = {"fp32": [], "fp16": [], "flips": []}
    safe_stats = Stats()
    for n, m in leaves(safe16.dec, "safe16"):
        m.register_forward_hook(safe_stats.hook(n))

    stats = Stats()
    names = {}
    for prefix, root in (("enc", enc.enc), ("dec", dec.dec)):
        for n, m in leaves(root, prefix):
            m.register_forward_hook(stats.hook(n))
            names[n] = m
    # fp16 쪽 층 출력(상대 차이 비교용)
    cap32, cap16 = {}, {}
    for (n, m), (_, m16) in zip(leaves(dec.dec, "dec"), leaves(dec16.dec, "dec")):
        m.register_forward_hook(lambda mod, a, o, n=n: cap32.__setitem__(n, o) if torch.is_tensor(o) else None)
        m16.register_forward_hook(lambda mod, a, o, n=n: cap16.__setitem__(n, o) if torch.is_tensor(o) else None)

    fonts = [ROOT / "target/handwriting/ai36.ttf"] + cf.pick_fonts(args.fonts, args.seed)
    err = defaultdict(lambda: {"rel": 0.0, "inf": 0})
    final_err, comp_max, n_glyphs = [], 0.0, 0
    with torch.no_grad():
        for fi, (font, refs, targets) in enumerate(build(fonts, args.per_font, args.seed)):
            imgs = torch.stack([dm.to_tensor(refs[c]) for c in refs]).to(DEV)
            feat, skip = [], []
            for i in range(len(imgs)):  # 앱처럼 한 자씩
                f, s = enc(imgs[i:i + 1])
                feat.append(f[0]); skip.append(s[0])
            mem = torch.zeros(cf.N_ADDR, *feat[0].shape[1:], device=DEV)
            skip_mem = torch.zeros(cf.N_ADDR, *skip[0].shape[1:], device=DEV)
            count = torch.zeros(cf.N_ADDR, device=DEV)
            for ch, f, s in zip(refs, feat, skip):
                for r, a in enumerate(cf.addresses(ch)):
                    mem[a] += f[r]; skip_mem[a] += s[r]; count[a] += 1
            nz = count > 0
            mem[nz] /= count[nz, None, None, None]
            skip_mem[nz] /= count[nz, None, None, None]
            for s0 in range(0, len(targets), cf.BATCH):
                addr = torch.as_tensor([cf.addresses(c) for c in targets[s0:s0 + cf.BATCH]], device=DEV)
                out32 = dec(mem, skip_mem, addr)
                comp_max = max(comp_max, float((mem + dec.persistent).abs().max()))
                out16 = dec16(mem.half(), skip_mem.half(), addr).float()
                final_err.append(float((out32 - out16).abs().max()))
                s32 = safe32(mem, skip_mem, addr)
                s16 = safe16(mem.half(), skip_mem.half(), addr).float()
                safe_err["fp32"].append(float((s32 - out32).abs().max()))
                safe_err["fp16"].append(float((s16 - out32).abs().nan_to_num(float("inf")).max()))
                a8 = ((out32.clamp(-1, 1) + 1) * 127.5).to(torch.uint8)
                b8 = ((s16.clamp(-1, 1) + 1) * 127.5).to(torch.uint8)
                safe_err["flips"] += ((a8 < 128) != (b8 < 128)).sum((1, 2, 3)).tolist()
                n_glyphs += len(addr)
                for n, y in cap32.items():
                    y16 = cap16[n].float()
                    e = err[n]
                    e["inf"] += int((~torch.isfinite(y16)).sum())
                    fin = torch.isfinite(y16)
                    d = (y - y16).abs()[fin].max() if fin.any() else torch.tensor(float("inf"))
                    e["rel"] = max(e["rel"], float(d / y.abs().max().clamp_min(1e-12)))
            print(f"[{fi + 1}/{len(fonts)}] {font}: {len(targets)}자, 누적 최종 최대 차이 {max(final_err):.3f}", flush=True)

    rows = []
    for n, r in stats.rows.items():
        row = {"layer": n, **r}
        if "Norm" in r["type"]:
            row["sq_max"] = r["in_max"] ** 2
        row["fp16_rel_err"] = err[n]["rel"] if n in err else ""
        row["fp16_inf"] = err[n]["inf"] if n in err else ""
        rows.append(row)
    keys = ["layer", "type", "calls", "in_max", "out_max", "out_q", "skew", "sq_max", "fp16_rel_err", "fp16_inf"]
    with open(OUT / "ranges.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows({k: (f"{v:.4g}" if isinstance(v, float) else v) for k, v in r.items()} for r in rows)
    over = [r for r in rows if r["out_max"] > FP16_MAX or r["in_max"] > FP16_MAX]
    coarse = [r for r in rows if r["out_max"] >= 16384]
    norms = [r for r in rows if "sq_max" in r and r["sq_max"] > FP16_MAX]
    first_inf = next((r["layer"] for r in rows if r.get("fp16_inf")), None)
    report = [
        f"장치 {DEV}, 폰트 {len(fonts)}개, 디코딩 글자 {n_glyphs}개",
        f"디코더 입력 comp(평균 + 영속 메모리) 최대 |x| {comp_max:.0f}",
        f"최대 |x|가 fp16 최댓값(65,504)을 넘는 층 {len(over)}개: " + ", ".join(f"{r['layer']}({r['type']}) {max(r['in_max'], r['out_max']):.0f}" for r in over),
        f"출력 최대 |x| 16,384 이상(간격 16)인 층 {len(coarse)}개: " + ", ".join(f"{r['layer']} {r['out_max']:.0f}" for r in coarse),
        f"정규화 층 중 입력 최대² > 65,504(분산 계산이 fp16이면 넘침) {len(norms)}개: " + ", ".join(f"{r['layer']} {r['in_max']:.0f}" for r in norms),
        "층별 최대 |x| 상위 10: " + ", ".join(f"{r['layer']}({r['type']}) {r['out_max']:.0f}" for r in sorted(rows, key=lambda r: -r["out_max"])[:10]),
        "채널 쏠림 상위 5: " + ", ".join(f"{r['layer']} ×{r['skew']:.0f}" for r in sorted(rows, key=lambda r: -r["skew"])[:5]),
        f"PyTorch fp16({DEV}) 디코더 최종 출력 최대 차이 {max(final_err):.3f}(−1..1 범위), 첫 inf/nan 층 {first_inf}",
    ]
    fl = np.array(safe_err["flips"])
    safe_max = max(r["out_max"] for r in safe_stats.rows.values())
    report += [
        f"fp16 안전 변환(`fp16_safe`): fp32끼리 원래와 최종 최대 차이 {max(safe_err['fp32']):.1e}, "
        f"fp16 계산은 원래 fp32와 최종 최대 차이 {max(safe_err['fp16']):.3f}, 흑백 뒤집힌 글자 {(fl > 0).mean():.1%}"
        f"(평균 {fl.mean():.2f}px, 최대 {fl.max()}px), 층 출력 최대 |x| {safe_max:.0f}",
    ]
    (OUT / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report), f"\n→ {OUT}", sep="")


if __name__ == "__main__":
    main()
