"""분할 학습 정답 생성기: 부품 참조(composite) 폰트에서 「역할별 픽셀 마스크」를 정확히 만든다.

붙은 글자에서는 한 픽셀이 두 역할에 속한다(초성 획이 모음 획 위를 지난다). 그래서 정답은 소프트맥스가 아니라 역할마다 따로인
이진 마스크 3장(L, V, T)이다(다중 라벨).

만드는 법(dmfont의 render_center_no_offset과 같은 기하를 쓴다):
  1. 전체 음절을 그려 「그리는 원점(-offset), 캔버스 크기(roi), 잉크 자르기 상자, 패딩」을 얻는다.
  2. 부품이 하나만 남은 폰트(role font)를 만든다: composite 글리프에서 k번째 컴포넌트만 남긴다(변환 유지).
  3. 그 글리프를 같은 원점·같은 캔버스에 그리고, 전체 글자의 자르기 상자·패딩·리사이즈를 그대로 적용한다.
  → 세 마스크는 전체 이미지와 같은 128×128 좌표에 있다.

자체 검증(정답을 학습에 쓰기 전에 통과해야 한다):
  union   세 마스크의 합이 전체 글자 잉크를 재구성하는가(IoU)
  region  각 마스크가 자기 역할 구역(slot_split.role_masks) 안에 얼마나 있는가(컴포넌트가 자모 하나씩·L/V/T 순서라는 가정 검증)
  touch   붙은 음절(자연 상태) 비율

실행: python ml/handwriting/pq_seg_data.py check [--fonts all] [--n 400]
      python ml/handwriting/pq_seg_data.py build [--per-font 3000]
      python ml/handwriting/pq_seg_data.py build --group-cap 4000 --out ml/runs/piece_quality/seg_full
        (fetch_composite.py가 모은 조합형까지 학습에 넣는다. 같은 디자인(굵기 묶음)마다 최대 4000자를 굵기별로 나눠 뽑고,
         기존 학습 폰트도 폰트마다 4000자까지 쓴다. 검증·시험은 seg/의 것을 그대로 쓴다)
"""
import argparse
import csv
import io
import json
import os
import random
import sys
import time
from pathlib import Path

import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "experiments/composition-level"))
import pq_subtract as pq  # noqa: E402
import slot_split as ss  # noqa: E402
from vg_measure import composite_parts, piece_contours as pq_contours  # noqa: E402

FONTS = ROOT / "datasets/handwriting_fonts/ttf"
EXTRA = ROOT / "datasets/handwriting_fonts/composite"  # fetch_composite.py가 모은 조합형(id "extra/<파일>")


def font_path(font_id: str) -> Path:
    if font_id.startswith("extra/"):
        return EXTRA / "ttf" / f"{font_id[6:]}.ttf"
    return FONTS / f"{font_id.replace('/', '__')}.ttf"
OUT = ROOT / "ml/runs/piece_quality/seg"
SIZE = 128


def syllable(cho: int, jung: int, jong: int) -> str:
    return chr(0xAC00 + cho * 588 + jung * 28 + jong)


def contours_mask(contours, width: int, height: int, ss_factor: int = 4) -> np.ndarray:
    """윤곽(픽셀 좌표 다각형들) → 채운 마스크(0/255 잉크가 255).

    TrueType의 nonzero 채우기와 같게, 윤곽마다 감김 방향(±1)을 더해 0이 아닌 곳을 잉크로 친다.
    (윤곽을 그리는 순서에 따라 구멍이 덮이는 일이 없다.) 4배로 그려 줄여서 가장자리를 부드럽게 한다.
    """
    def area(c):
        return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(c, c[1:] + c[:1]))

    polys = [c for c in contours if len(c) >= 3]
    if not polys:
        return np.zeros((height, width), np.uint8)
    wind = np.zeros((height * ss_factor, width * ss_factor), np.int16)
    for c in polys:
        one = Image.new("L", (width * ss_factor, height * ss_factor), 0)
        ImageDraw.Draw(one).polygon([(x * ss_factor, y * ss_factor) for x, y in c], fill=1)
        wind += np.asarray(one, np.int16) * int(np.sign(area(c)))
    fill = Image.fromarray(((wind != 0) * 255).astype(np.uint8))
    return np.asarray(fill.resize((width, height), Image.BOX))


class RoleRenderer:
    """전체 글자(폰트 렌더러)와 역할 글자(부품 윤곽을 직접 그림)를 같은 프레임에 그려 (전체, [L, V, T])를 낸다.

    역할 글자는 전체 글자와 같은 원점·배율·자르기·패딩을 쓴다. 부품 윤곽은 composite의 변환을 그대로 적용한다.
    """

    def __init__(self, path: Path, proc, sample: int = 1500, seed: int = 0):
        self.path = path
        self.proc = proc
        self.font = ImageFont.truetype(str(path), proc.font_size)
        ft = TTFont(str(path))
        cmap = ft.getBestCmap()
        have = [chr(c) for c in range(0xAC00, 0xD7A4) if c in cmap]
        pick = random.Random(seed).sample(have, min(sample, len(have)))
        # dmfont는 폰트의 모든 음절 크기의 최댓값을 쓴다. 여기서는 표본으로 정한다(폰트마다 하나의 고정 배율).
        self.fontmax = max(max(proc.get_charsize(c, self.font)) for c in pick)
        self.ft, self.gs = ft, ft.getGlyphSet()
        self.scale = proc.font_size / ft["head"].unitsPerEm
        self.ascent = self.font.getmetrics()[0]

    def render(self, ch: str):
        fr = self.frame(ch)
        if fr is None:
            return None
        full, finish, ox, oy, rw, rh = fr
        parts = composite_parts(self.ft, self.gs, ch)
        if not parts:
            return None
        s, asc = self.scale, self.ascent
        roles = []
        for name, transform in parts:
            polys = [[(-ox + s * x, -oy + asc - s * y) for x, y in c] for c in pq_contours(self.gs, name, transform)]
            roles.append(contours_mask(polys, rw, rh))
        done = [finish(m) for m in roles]
        while len(done) < 3:  # 받침 없는 음절은 종성 정답이 빈 마스크다
            done.append(np.full((SIZE, SIZE), 255, np.uint8))
        return finish(full), done

    def frame(self, ch: str):
        """전체 글자(그린 크기 그대로)와 그것을 128×128로 옮기는 함수. 부품이 없는 폰트도 쓴다.

        반환: (전체 잉크 배열, finish, 원점 x, 원점 y, 폭, 높이) 또는 None(빈 글자·표본보다 큰 글자)
        """
        proc, font = self.proc, self.font
        size_x, size_y = font.getsize(ch)
        ox, oy = font.getoffset(ch)
        rw, rh = size_x - ox, size_y - oy
        if rw <= 0 or rh <= 0:
            return None
        img = Image.new("L", (rw, rh), 255)
        ImageDraw.Draw(img).text((-ox, -oy), ch, font=font)
        full = 255 - np.asarray(img)
        if not full.sum():
            return None
        cols, rows = full.sum(0).nonzero()[0], full.sum(1).nonzero()[0]
        w0, w1, h0, h1 = cols.min(), cols.max(), rows.min(), rows.max()
        canvas = int(self.fontmax)
        lm, tm = (canvas - rw) // 2, (canvas - rh) // 2
        rm, bm = canvas - rw - lm, canvas - rh - tm
        if min(lm, tm, rm, bm) < 0:  # 표본 최댓값보다 큰 글자: 배율을 못 맞추므로 버린다
            return None

        def finish(a):
            a = np.pad(a[h0:h1 + 1, w0:w1 + 1], ((tm, bm), (lm, rm)), "constant", constant_values=0)
            return np.asarray(Image.fromarray(255 - a).resize((SIZE, SIZE), resample=proc.resize_method))

        return full, finish, ox, oy, rw, rh


def order_roles(roles: list, masks: list, n_real: int):
    """부품 순서가 L/V/T가 아닌 폰트(noonnu/1765 등)를 위해, 구역 안 비율 합이 가장 큰 순서로 부품을 역할에 짝짓는다.

    roles는 render()의 [L, V, T] 후보(받침 없으면 T는 빈 마스크)다. 진짜 부품은 앞의 n_real개다.
    반환: (순서를 고친 roles, 평균 구역 안 비율)
    """
    from itertools import permutations
    rk = [r < 128 for r in roles]
    best, best_score = None, -1.0
    for perm in permutations(range(n_real)):
        score = sum((rk[p] & masks[k]).sum() / max(rk[p].sum(), 1) for k, p in enumerate(perm)) / n_real
        if score > best_score:
            best, best_score = perm, score
    return [roles[p] for p in best] + roles[n_real:], best_score


def parts_ok(ft: TTFont, gs, ch: str, has_final: bool):
    parts = composite_parts(ft, gs, ch)
    if not parts:
        return None
    return parts if len(parts) == (3 if has_final else 2) else None


def touching(img: np.ndarray, masks: list) -> bool:
    return pq.is_touching(img, masks)


def check_font(font_id: str, n: int, seed: int = 0) -> dict:
    from dmfont_try import FontProcessor
    path = font_path(font_id)
    proc = FontProcessor("kor")
    rr = RoleRenderer(path, proc)
    rng = random.Random(seed)
    cand = [syllable(c, v, t) for c in range(19) for v in range(21) for t in range(28)]
    rng.shuffle(cand)
    ious, inside, tch, used, skipped = [], [], [], 0, 0
    fm = np.array([])
    for ch in cand:
        if used >= n:
            break
        code = ord(ch) - 0xAC00
        has_final = code % 28 > 0
        if not parts_ok(rr.ft, rr.gs, ch, has_final):
            skipped += 1
            continue
        out = rr.render(ch)
        if out is None:
            continue
        full, roles = out
        reg = ss.noto_regions([ch])
        if ch not in reg:
            continue
        masks = ss.role_masks(*reg[ch], full)
        if masks is None:
            continue
        ink = full < 128
        roles, _ = order_roles(roles, masks, 3 if has_final else 2)
        rk = [r < 128 for r in roles]
        union = rk[0] | rk[1] | rk[2]
        ious.append((ink & union).sum() / max((ink | union).sum(), 1))
        row = []
        for k in range(3 if has_final else 2):
            row.append((rk[k] & masks[k]).sum() / max(rk[k].sum(), 1))
        inside.append(row)
        tch.append(touching(full, masks))
        used += 1
    per_role = [float(np.mean([r[k] for r in inside if len(r) > k])) for k in range(3)]
    return {"font": font_id, "n": used, "skipped_noncomposite": skipped, "union_iou": float(np.mean(ious)),
            "union_iou_min": float(np.min(ious)), "in_region": per_role, "touching": float(np.mean(tch))}


_REG: dict = {}


def regions_of(ch: str):
    """구역 표는 폰트와 무관하므로 글자별로 한 번만 구한다(못 구한 글자는 None).
    pq_seg_contour가 전체 음절을 한 번에 구해 둔 표(seg_contour/regions.pkl)가 있으면 그것을 쓴다."""
    if not _REG:
        cache = ROOT / "ml/runs/piece_quality/seg_contour/regions.pkl"
        if cache.exists():
            import pickle
            reg = pickle.loads(cache.read_bytes())
            _REG.update({syllable(c, v, t): None for c in range(19) for v in range(21) for t in range(28)})  # 표에 없는 글자는 못 구한 글자
            _REG.update(reg)
    if ch not in _REG:
        _REG[ch] = ss.noto_regions([ch]).get(ch)
    return _REG[ch]


def build_font(font_id: str, n: int, seed: int = 0) -> dict:
    """폰트 하나에서 n개 음절의 (전체, 구역 3장, 정답 3장)을 만든다. 이진 배열은 packbits로 줄인다."""
    from dmfont_try import FontProcessor
    path = font_path(font_id)
    rr = RoleRenderer(path, FontProcessor("kor"))
    cand = [syllable(c, v, t) for c in range(19) for v in range(21) for t in range(28)]
    random.Random(seed).shuffle(cand)
    fulls, regs, gts, chars, finals = [], [], [], [], []
    for ch in cand:
        if len(fulls) >= n:
            break
        has_final = (ord(ch) - 0xAC00) % 28 > 0
        if not parts_ok(rr.ft, rr.gs, ch, has_final):
            continue
        out = rr.render(ch)
        if out is None:
            continue
        full, roles = out
        reg = regions_of(ch)
        if reg is None:
            continue
        masks = ss.role_masks(*reg, full)
        if masks is None:
            continue
        roles, _ = order_roles(roles, masks, 3 if has_final else 2)
        zero = np.zeros((SIZE, SIZE), bool)
        fulls.append(full)
        regs.append(np.packbits(np.stack(list(masks) + [zero] * (3 - len(masks)))))
        gts.append(np.packbits(np.stack([r < 128 for r in roles])))
        chars.append(ch)
        finals.append(has_final)
    return {"full": np.stack(fulls), "reg": np.stack(regs), "gt": np.stack(gts), "char": np.array(chars),
            "final": np.array(finals), "font": np.array([font_id] * len(fulls))}


def build_job(a) -> str:
    font_id, n, f = a
    if not f.exists():
        try:
            d = build_font(font_id, n)
        except Exception as e:  # 폰트별로 기록하고 계속한다
            return f"{font_id} 실패: {e!r}"
        np.savez_compressed(f, **d)
        return f"{font_id} {len(d['full'])}장"
    return f"{font_id} 있음"


def main() -> None:
    global OUT
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check", "build"])
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--per-font", type=int, default=3000)
    ap.add_argument("--extra", type=int, default=0, help="조합형 추가 폰트(composite/list.csv)에서 파일마다 뽑을 음절 수(0이면 안 씀)")
    ap.add_argument("--group-cap", type=int, default=0, help="같은 디자인 묶음당 음절 상한(굵기 수로 나눠 뽑는다). 주면 --extra·--per-font 대신 쓴다")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()
    old_out, OUT = OUT, args.out
    OUT.mkdir(parents=True, exist_ok=True)
    comp = json.loads((ROOT / "ml/runs/piece_quality/composite_fonts.json").read_text())["fonts"]
    fonts = [r for r in comp if r["composite_ratio"] >= 0.5]
    if args.group_cap:
        extra = list(csv.DictReader(open(EXTRA / "list.csv", encoding="utf-8")))
        size = {g: sum(r["group"] == g for r in extra) for g in {r["group"] for r in extra}}
        for r in fonts:  # 기존 조합형은 폰트 하나가 묶음 하나다. 학습 폰트만 늘리고 검증·시험은 그대로 둔다
            if r["split"] == "train":
                r["n"] = args.group_cap
        fonts += [{"font": r["id"], "split": "train", "maker": r["maker"], "n": -(-args.group_cap // size[r["group"]])}
                  for r in extra]
    elif args.extra:
        fonts += [{"font": r["id"], "split": "train", "maker": r["maker"], "n": args.extra}
                  for r in csv.DictReader(open(EXTRA / "list.csv", encoding="utf-8"))]
    if args.cmd == "check":
        res, t0 = [], time.time()
        for r in fonts:
            try:
                x = check_font(r["font"], args.n)
                x["split"] = r["split"]
                x["maker"] = r["maker"]
                res.append(x)
                print(f"{r['split']:5s} {r['font']:30s} n={x['n']:3d} 합 IoU {x['union_iou']:.3f}(최소 {x['union_iou_min']:.2f}) "
                      f"구역 안 L {x['in_region'][0]:.2f} V {x['in_region'][1]:.2f} T {x['in_region'][2]:.2f} "
                      f"자연 붙음 {x['touching']:.0%} ({time.time() - t0:.0f}s)", flush=True)
            except Exception as e:  # 폰트별로 기록하고 계속한다
                print(f"{r['font']} 실패: {e!r}", flush=True)
                res.append({"font": r["font"], "error": repr(e)})
        (OUT / "check.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        from multiprocessing import Pool
        parts_dir = OUT / "parts"
        parts_dir.mkdir(exist_ok=True)
        t0 = time.time()
        jobs = []
        for r in fonts:  # 폰트별로 저장해 두어 중간에 끊겨도 이어서 할 수 있다
            f = parts_dir / f"{r['split']}__{r['font'].replace('/', '__')}.npz"
            old = old_out / "parts" / f.name
            # 검증·시험(그리고 글자 수를 늘리지 않는 학습 폰트)은 seg/에서 만든 것을 그대로 쓴다
            if not f.exists() and old.exists() and OUT != old_out and "n" not in r:
                f.symlink_to(old)
            jobs.append((r["font"], r.get("n", args.per_font), f))
        with Pool(args.jobs) as pool:
            for i, msg in enumerate(pool.imap_unordered(build_job, jobs)):
                print(f"[{i + 1}/{len(jobs)}] {msg} ({time.time() - t0:.0f}s)", flush=True)
        for name in ("train", "val", "test"):
            zs = [np.load(p) for p in sorted(parts_dir.glob(f"{name}__*.npz"))]
            tmp = OUT / f"data_{name}.tmp.npz"  # 다 쓴 뒤에 이름을 바꾼다(중간에 멈추면 data_*.npz가 없으므로 다시 만든다)
            np.savez_compressed(tmp, **{k: np.concatenate([z[k] for z in zs]) for k in zs[0].files})
            os.replace(tmp, OUT / f"data_{name}.npz")


if __name__ == "__main__":
    main()
