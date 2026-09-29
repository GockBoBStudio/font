"""가중치 fp32 LiteRT 모델과 가중치 fp16 모델(`fp16_weights.py`)의 생성 결과를 여러 폰트로 비교한다(Mac CPU).

    uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy>=2' --with torch --with torchvision \
        --with litert-torch --with fonttools --with sconf --with tqdm --with h5py --with fire --with scikit-image \
        python ml/ondevice/compare_fp16.py [--fonts N] [--per-font 320]

- 폰트: `datasets/handwriting_fonts/ttf`에서 참고 36자(`ml/splits/chars.json`)가 모두 있는 폰트를 무작위로 고르고,
  사용자 손글씨 `target/handwriting/ai36.ttf`를 더한다(이것만 KS X 1001 전부).
- 폰트마다 앱과 같은 순서로 만든다: 참고 36자 인코딩 → 주소별 평균 + 영속 메모리 → 배치 32 디코딩.
  만들 글자는 참고가 덮는 KS X 1001 음절 중 폰트에 있는 것에서 `--per-font`자를 고른다.
- 비교(글자 이미지를 앱처럼 0–255로 바꾼 뒤): fp16과 fp32의 픽셀 차이, 128 기준 흑백이 뒤집힌 픽셀 수,
  폰트의 실제 글자와의 SSIM·L1(둘 다).
- 결과: ml/runs/ondevice/fp16_compare/ glyphs.csv(글자마다), fonts.csv(폰트마다), report.txt, worst.png(뒤집힘 많은 글자)
"""

import argparse
import csv
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
from ai_edge_litert.interpreter import Interpreter
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont
from skimage.metrics import structural_similarity

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/ondevice"))
import export_onnx as ex  # noqa: E402

dm = ex.dm
MODELS = ROOT / "ml/runs/ondevice"
OUT = MODELS / "fp16_compare"
BATCH, N_ADDR = 32, 68
REFS = json.loads((ROOT / "ml/splits/chars.json").read_text())["ref"]
KS = dm.ks_x_1001()


def addresses(ch: str) -> list[int]:
    k = ord(ch) - 0xAC00
    return [k // 588, 19 + (k % 588) // 28, 40 + k % 28]


class Model:
    """앱(`LiteRtDmActivity`)과 같은 계산. `suffix`가 ""이면 fp32 가중치, "_wfp16"이면 fp16 가중치."""

    def __init__(self, suffix: str, threads: int):
        self.enc = Interpreter(str(MODELS / f"dm_encoder{suffix}.tflite"), num_threads=threads)
        self.dec = Interpreter(str(MODELS / f"dm_decoder_b{BATCH}{suffix}.tflite"), num_threads=threads)
        self.enc.allocate_tensors()
        self.dec.allocate_tensors()
        self.persistent = np.fromfile(MODELS / "persistent.bin", dtype="<f4").reshape(N_ADDR, 256, 16, 16)
        outs = self.enc.get_output_details()
        self.feat_idx = next(o["index"] for o in outs if o["shape"][2] == 256)
        self.skip_idx = next(o["index"] for o in outs if o["shape"][2] == 128)
        ins = self.dec.get_input_details()
        self.comp_idx = next(i["index"] for i in ins if i["shape"][2] == 256)
        self.skip_in = next(i["index"] for i in ins if i["shape"][2] == 128)
        self.out_idx = self.dec.get_output_details()[0]["index"]

    def encode(self, refs: dict[str, Image.Image]) -> tuple[np.ndarray, np.ndarray]:
        mem = np.zeros((N_ADDR, 256, 16, 16), np.float32)
        skip_mem = np.zeros((N_ADDR, 128, 32, 32), np.float32)
        count = np.zeros(N_ADDR)
        for ch, img in refs.items():
            self.enc.set_tensor(self.enc.get_input_details()[0]["index"], dm.to_tensor(img)[None].numpy())
            self.enc.invoke()
            feat, skip = self.enc.get_tensor(self.feat_idx)[0], self.enc.get_tensor(self.skip_idx)[0]
            for r, a in enumerate(addresses(ch)):
                mem[a] += feat[r]
                skip_mem[a] += skip[r]
                count[a] += 1
        nz = count > 0
        mem[nz] /= count[nz, None, None, None]
        skip_mem[nz] /= count[nz, None, None, None]
        return mem + self.persistent, skip_mem

    def decode(self, mem: np.ndarray, skip_mem: np.ndarray, targets: list[str]) -> np.ndarray:
        out = []
        for s in range(0, len(targets), BATCH):
            chunk = targets[s:s + BATCH]
            addr = np.array([addresses(chunk[min(i, len(chunk) - 1)]) for i in range(BATCH)])
            self.dec.set_tensor(self.comp_idx, mem[addr])
            self.dec.set_tensor(self.skip_in, skip_mem[addr])
            self.dec.invoke()
            out.append(self.dec.get_tensor(self.out_idx)[: len(chunk), 0])
        img = np.concatenate(out)
        # 앱과 같은 0–255 변환(버림)
        return ((np.clip(img, -1, 1) + 1) * 127.5).astype(np.uint8)


def ci(xs: list[float]) -> str:
    x = np.asarray(xs)
    half = 1.96 * x.std(ddof=1) / np.sqrt(len(x))
    return f"평균 {x.mean():+.2e}, 95% 구간 [{x.mean() - half:+.2e}, {x.mean() + half:+.2e}], 폰트 {len(x)}개"


def pick_fonts(n: int, seed: int) -> list[Path]:
    paths = sorted((ROOT / "datasets/handwriting_fonts/ttf").glob("*.ttf"))
    random.Random(seed).shuffle(paths)
    out = []
    for p in paths:
        try:
            cmap = TTFont(str(p), lazy=True).getBestCmap()
        except Exception:
            continue
        if all(ord(c) in cmap for c in REFS) and sum(ord(c) in cmap for c in KS) >= 2000:
            out.append(p)
        if len(out) == n:
            break
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts", type=int, default=1000)  # 기본: 조건 맞는 폰트 전부
    ap.add_argument("--per-font", type=int, default=320)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    models = {"fp32": Model("", args.threads), "fp16": Model("_wfp16", args.threads)}
    fonts = [ROOT / "target/handwriting/ai36.ttf"] + pick_fonts(args.fonts, args.seed)
    covered = set().union(*(dm.comps(c) for c in REFS))

    glyph_rows, font_rows, worst = [], [], []
    seconds = {k: 0.0 for k in models}
    for fi, path in enumerate(fonts):
        try:
            rendered = dm.render(path.read_bytes())
        except OSError as e:  # 일부 글리프를 FreeType이 그리지 못하는 폰트
            print(f"[{fi + 1}/{len(fonts)}] {path.stem}: 건너뜀({e})", flush=True)
            continue
        refs = {c: rendered[c] for c in REFS}
        user = fi == 0
        # 사용자 폰트에는 쓴 글자만 있어 실제 글자 없이 전부 만든다
        pool = [c for c in KS if (user or c in rendered) and c not in refs and dm.comps(c) <= covered]
        targets = pool if user else sorted(random.Random(args.seed + fi).sample(pool, min(args.per_font, len(pool))))
        imgs, feat_diff = {}, None
        mems = {}
        for k, m in models.items():
            t = time.time()
            mems[k] = m.encode(refs)
            imgs[k] = m.decode(*mems[k], targets)
            seconds[k] += time.time() - t
        feat_diff = float(np.abs(mems["fp16"][0] - mems["fp32"][0]).max() / np.abs(mems["fp32"][0]).max())
        a, b = imgs["fp32"].astype(np.int16), imgs["fp16"].astype(np.int16)
        diff = np.abs(a - b)
        flips = ((a < 128) != (b < 128)).sum((1, 2))
        rows = []
        for i, ch in enumerate(targets):
            r = {"font": path.stem, "char": ch, "mean_abs": diff[i].mean(), "max_abs": int(diff[i].max()), "changed": float((diff[i] > 0).mean()),
                 "flips": int(flips[i])}
            if not user:
                gt = np.asarray(rendered[ch], dtype=np.uint8)
                for k in models:
                    r[f"ssim_{k}"] = structural_similarity(gt, imgs[k][i], data_range=255)
                    r[f"l1_{k}"] = np.abs(gt.astype(np.int16) - imgs[k][i]).mean() / 255
            rows.append(r)
            worst.append((int(flips[i]), path.stem, ch, imgs["fp32"][i], imgs["fp16"][i]))
        worst = sorted(worst, key=lambda w: -w[0])[:24]
        glyph_rows += rows
        fr = {"font": path.stem, "glyphs": len(rows), "enc_mem_rel_max": feat_diff,
              "mean_abs": float(np.mean([r["mean_abs"] for r in rows])),
              "max_abs": max(r["max_abs"] for r in rows),
              "flip_glyphs": sum(r["flips"] > 0 for r in rows), "max_flips": max(r["flips"] for r in rows)}
        if not user:
            for k in models:
                fr[f"l1_{k}"] = float(np.mean([r[f"l1_{k}"] for r in rows]))
                fr[f"ssim_{k}"] = float(np.mean([r[f"ssim_{k}"] for r in rows]))
        font_rows.append(fr)
        print(f"[{fi + 1}/{len(fonts)}] {path.stem}: {len(rows)}자, 평균 차이 {fr['mean_abs']:.3f}, 최대 {fr['max_abs']}, "
              f"뒤집힌 글자 {fr['flip_glyphs']}, 최대 뒤집힘 {fr['max_flips']}px"
              + (f", SSIM {fr['ssim_fp32']:.4f}/{fr['ssim_fp16']:.4f}" if not user else ""), flush=True)

    for name, rows in (("glyphs", glyph_rows), ("fonts", font_rows)):
        keys = list(dict.fromkeys(k for r in rows for k in r))
        with open(OUT / f"{name}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows({k: (round(v, 6) if isinstance(v, float) else v) for k, v in r.items()} for r in rows)

    g = glyph_rows
    flips = np.array([r["flips"] for r in g])
    stock = [r for r in g if "ssim_fp32" in r]
    ds = np.array([r["ssim_fp16"] - r["ssim_fp32"] for r in stock])
    dl = np.array([r["l1_fp16"] - r["l1_fp32"] for r in stock])
    report = [
        f"폰트 {len(fonts)}개(사용자 1 + 공개 {len(fonts) - 1}), 글자 {len(g)}개",
        f"픽셀 차이(0–255): 평균 {np.mean([r['mean_abs'] for r in g]):.4f}, 최대 {max(r['max_abs'] for r in g)}, "
        f"값이 바뀐 픽셀 {np.mean([r['changed'] for r in g]):.3%}, 글자별 최대 차이 중앙값 {np.median([r['max_abs'] for r in g]):.0f}",
        f"흑백 뒤집힘(128 기준): 글자 {len(g)}개 중 {int((flips > 0).sum())}개({(flips > 0).mean():.2%})에서 한 픽셀 이상, "
        f"5px 이상 {int((flips >= 5).sum())}개, 최대 {flips.max()}px(글자 16,384px 중)",
        f"인코더 메모리 상대 차이 최대 {max(r['enc_mem_rel_max'] for r in font_rows):.1e}",
        f"실제 글자 대비(공개 폰트 {len(stock)}자): SSIM fp32 {np.mean([r['ssim_fp32'] for r in stock]):.5f}, "
        f"fp16 {np.mean([r['ssim_fp16'] for r in stock]):.5f}, 차이 평균 {ds.mean():+.2e}(표준편차 {ds.std():.1e}, "
        f"최대 |차이| {np.abs(ds).max():.1e}); L1 차이 평균 {dl.mean():+.2e}",
        # 한 폰트 안의 글자는 서로 독립이 아니라 폰트별 평균으로 신뢰구간을 낸다
        "폰트별 평균 SSIM 차이(fp16 − fp32): " + ci([f["ssim_fp16"] - f["ssim_fp32"] for f in font_rows if "ssim_fp32" in f]),
        "폰트별 평균 L1 차이(fp16 − fp32): " + ci([f["l1_fp16"] - f["l1_fp32"] for f in font_rows if "l1_fp32" in f]),
        f"Mac CPU 시간(인코딩+디코딩 합): fp32 {seconds['fp32']:.0f}초, fp16 {seconds['fp16']:.0f}초",
    ]
    (OUT / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report))

    cell = 96
    sheet = Image.new("L", (cell * 3, (cell + 14) * len(worst)), 255)
    draw = ImageDraw.Draw(sheet)
    label = ImageFont.truetype(str(ROOT / "experiments/composition-level/fonts/NotoSansKR-Static400.ttf"), 10)
    for i, (n, font, ch, a32, a16) in enumerate(worst):
        y = i * (cell + 14)
        d = 255 - np.minimum(255, np.abs(a32.astype(np.int16) - a16) * 8).astype(np.uint8)
        for j, im in enumerate((a32, a16, d)):
            sheet.paste(Image.fromarray(im).resize((cell, cell)), (j * cell, y))
        draw.text((2, y + cell), f"{font[:24]} {ch} {n}px", font=label, fill=0)
    sheet.save(OUT / "worst.png")
    print(f"→ {OUT}")


if __name__ == "__main__":
    main()
