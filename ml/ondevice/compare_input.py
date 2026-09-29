"""단말기 입력(Rust `font_core::dm_input`)과 서버 입력(Python `make_input.py`, Pillow + FreeType)으로 만든 글자를 비교한다.

    cargo build --release -p font_core --example dm_input
    uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy>=2' --with torch --with torchvision \
        --with ai-edge-litert --with fonttools --with sconf --with tqdm --with h5py --with fire --with scikit-image \
        python ml/ondevice/compare_input.py [--fonts 40] [--per-font 400]

- 폰트: 쓴 글자 TTF(`target/handwriting/ai36.ttf`, `ml/runs/handwriting/written.ttf`)와, 공개 손글씨 폰트를 참고 36자만
  남기고 힌팅을 지운 것(`written_font`처럼 명령어 없는 TrueType이라 FreeType가 같은 자동 힌팅 경로를 탄다).
- 공개 폰트는 만들 글자 중 `--per-font`자만 무작위로 만든다(쓴 글자 TTF는 전부).
- 두 입력으로 같은 LiteRT fp32 모델(`compare_fp16.Model`)을 돌려, 서로의 차이(0–255, 128 기준 흑백 뒤집힘)와 공개 폰트의
  실제 글자 대비 SSIM을 낸다. 입력 자체의 차이(참고 이미지, 변환)도 적는다.
- 결과: ml/runs/ondevice/input_compare/ fonts.csv, report.txt
"""

import argparse
import csv
import io
import random
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from fontTools import subset
from fontTools.ttLib import TTFont
from skimage.metrics import structural_similarity

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/ondevice"))
sys.path.insert(0, str(ROOT / "ml/server"))
import compare_fp16 as cf  # noqa: E402
import dmfont_server as server  # noqa: E402

dm = cf.dm
OUT = cf.MODELS / "input_compare"
RUST = ROOT / "target/release/examples/dm_input"
SIZE = 128


def python_input(ttf: bytes) -> bytes:
    """`make_input.py`와 같은 계산."""
    refs = dm.render(ttf)
    chars = sorted(refs)
    covered = set().union(*(dm.comps(c) for c in chars))
    targets = [c for c in server.KS if dm.comps(c) <= covered]
    out = bytearray(struct.pack("<I", len(chars)))
    for c in chars:
        out += struct.pack("<I", ord(c)) + np.asarray(refs[c], dtype=np.uint8).tobytes()
    out += struct.pack("<4f", *server.geometry(ttf, chars))
    out += struct.pack("<I", len(targets)) + b"".join(struct.pack("<I", ord(c)) for c in targets)
    return bytes(out)


def rust_input(ttf: bytes) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        src, dst = Path(d) / "in.ttf", Path(d) / "out.bin"
        src.write_bytes(ttf)
        subprocess.run([str(RUST), str(src), str(dst)], check=True, capture_output=True)
        return dst.read_bytes()


def parse(b: bytes):
    n, pos = struct.unpack_from("<I", b)[0], 4
    refs = {}
    for _ in range(n):
        cp = struct.unpack_from("<I", b, pos)[0]
        refs[chr(cp)] = np.frombuffer(b, np.uint8, SIZE * SIZE, pos + 4).reshape(SIZE, SIZE)
        pos += 4 + SIZE * SIZE
    geo = struct.unpack_from("<4f", b, pos)
    pos += 16
    count = struct.unpack_from("<I", b, pos)[0]
    targets = [chr(c) for c in struct.unpack_from(f"<{count}I", b, pos + 4)]
    return refs, geo, targets


def strip(path: Path) -> bytes:
    """참고 36자만 남기고 힌팅(명령어, fpgm·prep·cvt)을 지운다."""
    font = TTFont(str(path))
    opts = subset.Options()
    opts.hinting = False
    s = subset.Subsetter(opts)
    s.populate(text="".join(cf.REFS))
    s.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    return buf.getvalue()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts", type=int, default=40)
    ap.add_argument("--per-font", type=int, default=400)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    model = cf.Model("", 8)
    cases = [(p.stem, p.read_bytes(), None) for p in (ROOT / "target/handwriting/ai36.ttf", ROOT / "ml/runs/handwriting/written.ttf")]
    cases += [(p.stem, strip(p), p) for p in cf.pick_fonts(args.fonts, args.seed)]

    rows = []
    for i, (name, ttf, source) in enumerate(cases):
        try:
            (pr, pg, pt), (rr, rg, rt) = parse(python_input(ttf)), parse(rust_input(ttf))
            gt = dm.render(source.read_bytes()) if source is not None else None
        except (OSError, subprocess.CalledProcessError) as e:  # FreeType가 못 그리는 글리프, Rust가 읽지 않는 CFF 윤곽
            print(f"[{i + 1}/{len(cases)}] {name}: 건너뜀({e})", flush=True)
            continue
        assert list(pr) == list(rr) and pt == rt, name
        if source is not None:
            pt = sorted(random.Random(args.seed + i).sample(pt, min(args.per_font, len(pt))))
        ref_diff = np.stack([np.abs(pr[c].astype(int) - rr[c]) for c in pr])
        imgs = {k: model.decode(*model.encode(refs), pt) for k, refs in (("py", pr), ("rs", rr))}
        a, b = imgs["py"].astype(np.int16), imgs["rs"].astype(np.int16)
        flips = ((a < 128) != (b < 128)).sum((1, 2))
        # 두 입력의 변환 차이를 생성 이미지 한 변(128px)에서 폰트 단위로
        geo = np.abs(np.array(pg) - np.array(rg))
        r = {"font": name, "refs": len(pr), "glyphs": len(pt), "ref_mean_abs": ref_diff.mean(), "ref_max_abs": int(ref_diff.max()),
             "geo_x0": geo[0], "geo_y0": geo[1], "geo_sx_rel": geo[2] / pg[2], "geo_sy_rel": geo[3] / pg[3],
             "out_mean_abs": np.abs(a - b).mean(), "out_flip_mean": flips.mean(), "out_flip_max": int(flips.max())}
        if gt is not None:
            chars = [(j, c) for j, c in enumerate(pt) if c in gt and c not in pr]
            for k in imgs:
                r[f"ssim_{k}"] = float(np.mean([structural_similarity(np.asarray(gt[c]), imgs[k][j], data_range=255) for j, c in chars]))
        rows.append(r)
        print(f"[{i + 1}/{len(cases)}] {name}: 참고 |차| 평균 {r['ref_mean_abs']:.2f}, 변환 x0 {geo[0]:.2f}·y0 {geo[1]:.2f}, "
              f"생성 뒤집힘 평균 {r['out_flip_mean']:.1f}px" + (f", SSIM py {r['ssim_py']:.4f} rs {r['ssim_rs']:.4f}" if "ssim_py" in r else ""),
              flush=True)

    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(OUT / "fonts.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows({k: (round(v, 6) if isinstance(v, float) else v) for k, v in r.items()} for r in rows)
    pub = [r for r in rows if "ssim_py" in r]
    d = np.array([r["ssim_rs"] - r["ssim_py"] for r in pub])
    report = [
        f"폰트 {len(rows)}개(쓴 글자 2 + 공개 {len(pub)}), 생성 글자 {sum(r['glyphs'] for r in rows)}자",
        f"참고 이미지 |차| 평균 {np.mean([r['ref_mean_abs'] for r in rows]):.3f}, 최대 {max(r['ref_max_abs'] for r in rows)}",
        f"변환 차이 최대: x0 {max(r['geo_x0'] for r in rows):.2f}, y0 {max(r['geo_y0'] for r in rows):.2f} 폰트 단위(em 1000), "
        f"sx {max(r['geo_sx_rel'] for r in rows):.2%}, sy {max(r['geo_sy_rel'] for r in rows):.2%}",
        f"생성 글자 차이: |차| 평균 {np.mean([r['out_mean_abs'] for r in rows]):.3f}, 흑백 뒤집힘 글자당 평균 "
        f"{np.mean([r['out_flip_mean'] for r in rows]):.1f}px, 최대 {max(r['out_flip_max'] for r in rows)}px",
        f"공개 폰트 실제 글자 대비 SSIM: 서버 입력 {np.mean([r['ssim_py'] for r in pub]):.5f}, 단말기 입력 "
        f"{np.mean([r['ssim_rs'] for r in pub]):.5f}, 폰트별 차이(단말기 − 서버) " + cf.ci(list(d)),
    ]
    (OUT / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report), f"\n→ {OUT}", sep="")


if __name__ == "__main__":
    main()
