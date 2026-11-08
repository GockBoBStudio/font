"""부품 참조가 없는 폰트에서 분할 정답(역할별 픽셀 마스크)을 덩어리 단위로 만든다.

손글씨 폰트는 자모가 대개 서로 떨어진 잉크 덩어리라, 128×128 음절의 잉크 덩어리(연결 성분)마다 역할 구역(slot_split.role_masks)과
겹치는 비율로 역할을 정한다. 덩어리 하나가 두 구역에 걸치면(붙은 글자) 그 음절은 버린다. 그래서 붙은 글자는 정답이 없고,
붙은 글자는 부품 참조 폰트(pq_seg_data)의 정답으로 배운다.

  validate  부품 참조 폰트의 정답(seg/parts/*.npz)에 이 방법을 돌려, 채택률과 채택한 음절의 잉크 위 IoU를 잰다(방법 검증)
  measure   license_audit.csv의 폰트(기본 tier A)에서 폰트마다 채택률을 잰다
  build     license_audit.csv의 폰트(A·B)에서 폰트마다 채택한 음절을 최대 --cap개 모아 학습 데이터를 만든다.
            부품 참조 폰트(seg/parts)의 학습분을 --dup배로 더해(붙은 글자 정답은 거기에만 있다) seg_big/data_train.npz로,
            검증·시험은 seg 것을 그대로 쓴다(model2와 같은 시험으로 비교)

실행: python ml/handwriting/pq_seg_contour.py validate
      python ml/handwriting/pq_seg_contour.py measure [--tier A] [--n 300]
      python ml/handwriting/pq_seg_contour.py build [--cap 200] [--dup 3] [--jobs 8]
"""
import argparse
import csv
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_seg_data as sd  # noqa: E402
import slot_split as ss  # noqa: E402

ROOT = sd.ROOT
SEG = ROOT / "ml/runs/piece_quality/seg"
OUT = ROOT / "ml/runs/piece_quality/seg_contour"
INSIDE_MIN = 0.8  # 덩어리가 한 구역 안에 이만큼 들어야 그 역할로 본다
SPECK = 8  # 이보다 작은 덩어리(안티에일리어싱 부스러기)는 판정에서 빼고 가장 많이 겹친 구역에 붙인다


def contour_roles(full: np.ndarray, masks: list, n_real: int) -> list | None:
    """잉크 덩어리를 역할에 나눈 [L, V, T] 이진 마스크. 걸친 덩어리가 있거나 빈 역할이 있으면 None."""
    ink = full < 128
    lab, n = ndimage.label(ink)
    out = [np.zeros_like(ink) for _ in range(3)]
    for i in range(1, n + 1):
        comp = lab == i
        size = comp.sum()
        frac = [(comp & masks[k]).sum() / size for k in range(n_real)]
        k = int(np.argmax(frac))
        if size >= SPECK and frac[k] < INSIDE_MIN:
            return None
        out[k] |= comp
    if any(not out[k].any() for k in range(n_real)):
        return None
    return out


def iou(a: np.ndarray, b: np.ndarray, ink: np.ndarray) -> float:
    a, b = a & ink, b & ink
    u = (a | b).sum()
    return float((a & b).sum() / u) if u else 1.0


def validate() -> None:
    rows = []
    for p in sorted((SEG / "parts").glob("*.npz")):
        z = np.load(p)
        n = len(z["full"])
        reg = np.unpackbits(z["reg"], axis=1)[:, :3 * 128 * 128].reshape(n, 3, 128, 128).astype(bool)
        gt = np.unpackbits(z["gt"], axis=1)[:, :3 * 128 * 128].reshape(n, 3, 128, 128).astype(bool)
        kept, ious = 0, []
        for i in range(n):
            n_real = 3 if z["final"][i] else 2
            got = contour_roles(z["full"][i], list(reg[i]), n_real)
            if got is None:
                continue
            kept += 1
            ink = z["full"][i] < 128
            ious.append([iou(got[k], gt[i][k], ink) for k in range(n_real)] + ([np.nan] if n_real == 2 else []))
        m = np.nanmean(np.array(ious), 0) if ious else [np.nan] * 3
        rows.append({"font": p.stem, "n": n, "kept": kept, "iou": [round(float(x), 4) for x in m]})
        print(f"{p.stem:42s} 채택 {kept:4d}/{n} ({kept / n:.0%})  IoU L {m[0]:.3f} V {m[1]:.3f} T {m[2]:.3f}", flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "validate.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))


def all_regions(chars: list[str]) -> dict:
    """음절별 구역 표. 음절마다 따로 구하면 매번 자모 글꼴을 만들고 셰이핑해 느리므로 한 번에 구해 파일에 둔다."""
    import pickle
    cache = OUT / "regions.pkl"
    if cache.exists():
        return pickle.loads(cache.read_bytes())
    reg = ss.noto_regions(chars)
    OUT.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(pickle.dumps(reg))
    return reg


def measure(tier: str, n: int) -> None:
    from dmfont_try import FontProcessor
    audit = [r for r in csv.DictReader(open(ROOT / "datasets/handwriting_fonts/license_audit.csv")) if r["tier"] in tier.split(",")]
    cand = [sd.syllable(c, v, t) for c in range(19) for v in range(21) for t in range(28)]
    regions = all_regions(cand)
    print(f"구역 표 {len(regions)}자", flush=True)
    rows, t0 = [], time.time()
    for r in audit:
        path = sd.FONTS / f"{r['style'].replace('/', '__')}.ttf"
        try:
            rr = sd.RoleRenderer(path, FontProcessor("kor"))
        except Exception as e:  # 깨진 폰트는 적고 넘어간다
            rows.append({"style": r["style"], "error": repr(e)})
            continue
        cmap = rr.ft.getBestCmap()
        pick = [ch for ch in cand if ord(ch) in cmap]
        random.Random(0).shuffle(pick)
        tried = kept = 0
        for ch in pick[:n]:
            fr = rr.frame(ch)
            reg = regions.get(ch)
            if fr is None or reg is None:
                continue
            full = fr[1](fr[0])
            masks = ss.role_masks(*reg, full)
            if masks is None:
                continue
            tried += 1
            kept += contour_roles(full, masks, 3 if (ord(ch) - 0xAC00) % 28 else 2) is not None
        rows.append({"style": r["style"], "source": r["source"], "tried": tried, "kept": kept})
        print(f"{r['style']:40s} 채택 {kept:3d}/{tried} ({kept / max(tried, 1):.0%}) ({time.time() - t0:.0f}s)", flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"measure_{tier.replace(',', '')}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))


BIG = ROOT / "ml/runs/piece_quality/seg_big"
# 시험·검증 폰트와 제작자가 같은 폰트(독도: 폰트릭스)와 이미 부품 정답이 있는 폰트는 뺀다
EXCLUDE = {"google/dokdo"}
KEEP_MIN = 0.2  # 채택률이 이보다 낮은 폰트는 붙은 글자가 대부분이라 덩어리 정답이 치우친다


def build_one(style: str, cap: int) -> dict | None:
    """폰트 하나에서 덩어리 정답을 채택한 음절을 최대 cap개. 키와 배치는 pq_seg_data.build_font와 같다."""
    from dmfont_try import FontProcessor
    regions = all_regions([])
    rr = sd.RoleRenderer(sd.FONTS / f"{style.replace('/', '__')}.ttf", FontProcessor("kor"))
    cmap = rr.ft.getBestCmap()
    pick = [chr(c) for c in range(0xAC00, 0xD7A4) if c in cmap]
    random.Random(0).shuffle(pick)
    zero = np.zeros((sd.SIZE, sd.SIZE), bool)
    tried, rows = 0, []
    for ch in pick:
        if len(rows) >= cap or tried >= cap * 10:
            break
        fr, reg = rr.frame(ch), regions.get(ch)
        if fr is None or reg is None:
            continue
        full = fr[1](fr[0])
        masks = ss.role_masks(*reg, full)
        if masks is None:
            continue
        tried += 1
        has_final = (ord(ch) - 0xAC00) % 28 > 0
        got = contour_roles(full, masks, 3 if has_final else 2)
        if got is not None:
            rows.append((full, np.packbits(np.stack(list(masks) + [zero] * (3 - len(masks)))), np.packbits(np.stack(got)), ch, has_final))
    if not rows or len(rows) < KEEP_MIN * tried:
        return None
    full, reg, gt, ch, fin = zip(*rows)
    return {"full": np.stack(full), "reg": np.stack(reg), "gt": np.stack(gt), "char": np.array(ch),
            "final": np.array(fin), "font": np.array([style] * len(rows))}


def build_job(args) -> str:
    style, cap = args
    f = BIG / "parts" / f"{style.replace('/', '__')}.npz"
    if f.exists():
        return f"{style} 있음"
    try:
        d = build_one(style, cap)
    except Exception as e:  # 깨진 폰트는 적고 넘어간다
        return f"{style} 실패: {e!r}"
    if d is None:
        np.savez_compressed(f, skip=np.array(True))
        return f"{style} 채택률 낮음"
    np.savez_compressed(f, **d)
    return f"{style} {len(d['full'])}장"


def build(cap: int, dup: int, jobs: int) -> None:
    from multiprocessing import Pool
    comp = {r["font"] for r in json.loads((ROOT / "ml/runs/piece_quality/composite_fonts.json").read_text())["fonts"]
            if r["composite_ratio"] >= 0.5}
    styles = [r["style"] for r in csv.DictReader(open(ROOT / "datasets/handwriting_fonts/license_audit.csv"))
              if r["tier"] in ("A", "B") and r["style"] not in comp | EXCLUDE]
    cand = [sd.syllable(c, v, t) for c in range(19) for v in range(21) for t in range(28)]
    all_regions(cand)  # 일꾼들이 읽을 캐시를 먼저 만든다
    (BIG / "parts").mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with Pool(jobs) as pool:
        for i, msg in enumerate(pool.imap_unordered(build_job, [(s, cap) for s in styles])):
            print(f"[{i + 1}/{len(styles)}] {msg} ({time.time() - t0:.0f}s)", flush=True)
    zs = [z for z in (np.load(p) for p in sorted((BIG / "parts").glob("*.npz"))) if "skip" not in z.files]
    zs += [np.load(p) for p in sorted((SEG / "parts").glob("train__*.npz"))] * dup
    np.savez_compressed(BIG / "data_train.npz", **{k: np.concatenate([z[k] for z in zs]) for k in zs[0].files})
    for name in ("val", "test"):
        dst = BIG / f"data_{name}.npz"
        if not dst.exists():
            dst.symlink_to(SEG / f"data_{name}.npz")
    print(f"학습 {sum(len(z['full']) for z in zs)}장(덩어리 정답 폰트 {len(zs) - dup * len(list((SEG / 'parts').glob('train__*.npz')))}개)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["validate", "measure", "build"])
    ap.add_argument("--tier", default="A")
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--cap", type=int, default=200)
    ap.add_argument("--dup", type=int, default=3)
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args()
    if a.cmd == "build":
        build(a.cap, a.dup, a.jobs)
    else:
        validate() if a.cmd == "validate" else measure(a.tier, a.n)


if __name__ == "__main__":
    main()
