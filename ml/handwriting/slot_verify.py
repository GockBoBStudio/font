"""떼어 낸 자모 조각(`slot_split.py`) 검증 점수 비교. 표준 글자체(Noto Sans KR 자모 글리프)를 기준으로 잰다.

    PYTORCH_ENABLE_MPS_FALLBACK=1 uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' --with scipy \
        --with scikit-image --with freetype-py --with transformers --with torch --with torchvision --with fonttools \
        --with sconf --with tqdm --with h5py --with fire python ml/handwriting/slot_verify.py <참고 ttf> --name mine \
        [--labels ml/handwriting/slot_labels_mine.json]

- 기준: 조각을 떼어 낸 그 음절을 Noto로 모양 잡았을 때의 같은 역할 자모 글리프(`gen_guide.shape`). 같은 음절 안의
  자모라 배치·크기 조건이 같다.
- 점수(조각마다):
  - A 형태: 잉크 상자를 64×64에 비율 유지로 맞춘 뒤 뼈대끼리의 거리. `miss`는 기준 뼈대 → 조각(빠진 부분),
    `extra`는 조각 → 기준(남는 부분). `f1`은 3px 허용 겹침. `size`는 음절 잉크 상자 대비 조각 넓이 비율의 로그 차이.
    `box`는 음절 잉크 상자 기준 조각 상자의 IoU(위치·크기), `aspect`는 가로세로 비율의 로그 차이.
  - B 구조: 구멍 수 차이, 덩어리 수 차이(가까운 획은 붙여 셈).
  - C 임베딩: DINOv2-small CLS 코사인 유사도(조각 vs 기준 이미지).
  - D 일치도: 같은 슬롯 깔끔한 후보들과의 평균 IoU.
- 라벨(`--labels`): 대표 조각(D 최대)을 눈으로 보고 틀린 슬롯을 적은 JSON 목록. 있으면 점수마다 AUC를 낸다.
- 결과: ml/runs/handwriting/verify_<name>/ (scores.csv, review.png: 슬롯마다 기준·대표 조각·출처 음절, report.txt)
"""

import argparse
import collections
import csv
import json
import sys
from pathlib import Path

import freetype  # noqa: F401  (FreeTypePen)
import numpy as np
import torch
from fontTools.pens.freetypePen import FreeTypePen
from fontTools.pens.transformPen import TransformPen
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage
from skimage.morphology import skeletonize

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import slot_split as ss  # noqa: E402

guide = ss.guide
FIT = 64
EM_PX = 256  # Noto 기준 이미지의 em 한 변 픽셀


def noto_jamo(chars):
    """(음절, 역할) → (기준 자모 잉크 마스크, 음절 잉크 상자 대비 넓이 비율, 음절 잉크 상자 기준 자모 상자)."""
    table = {ch: ss.decompose(ch) for ch in chars}
    pieces, glyphs = guide.shape(table)
    out = {}
    for ch, p in pieces.items():
        masks = []
        for name, dx in p:
            pen = FreeTypePen(glyphs)
            glyphs[name].draw(TransformPen(pen, (1, 0, 0, 1, dx, 0)))
            k = EM_PX / guide.UPM
            arr = pen.array(width=EM_PX, height=EM_PX, transform=(k, 0, 0, k, 0, (guide.UPM - guide.ASCENT) * k))
            masks.append(arr > 0.5)
        whole = np.any(masks, axis=0)
        sy, sx = np.nonzero(whole)
        s_area = (sx.ptp() + 1) * (sy.ptp() + 1)
        for role, m in zip("LVT", masks):
            if m.any():
                y, x = np.nonzero(m)
                out[ch, role] = (m, (x.ptp() + 1) * (y.ptp() + 1) / s_area, relative_box(m, whole))
    return out


def relative_box(part, whole):
    """부분 잉크 상자를 전체 잉크 상자 기준 [0,1]² 좌표로."""
    sy, sx = np.nonzero(whole)
    y, x = np.nonzero(part)
    w, h = sx.ptp() + 1, sy.ptp() + 1
    return ((x.min() - sx.min()) / w, (y.min() - sy.min()) / h, (x.max() + 1 - sx.min()) / w, (y.max() + 1 - sy.min()) / h)


def aspect(mask) -> float:
    y, x = np.nonzero(mask)
    return (x.ptp() + 1) / (y.ptp() + 1)


def box_iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    area = lambda r: (r[2] - r[0]) * (r[3] - r[1])
    return inter / (area(a) + area(b) - inter)


def fit(mask: np.ndarray) -> np.ndarray:
    """잉크 상자를 FIT×FIT 가운데에 비율 유지로 맞춘다."""
    y, x = np.nonzero(mask)
    crop = mask[y.min():y.max() + 1, x.min():x.max() + 1]
    h, w = crop.shape
    k = (FIT - 4) / max(h, w)
    img = Image.fromarray((crop * 255).astype(np.uint8)).resize((max(1, round(w * k)), max(1, round(h * k))))
    canvas = Image.new("L", (FIT, FIT), 0)
    canvas.paste(img, ((FIT - img.width) // 2, (FIT - img.height) // 2))
    return np.asarray(canvas) > 127


def thin(mask):
    return skeletonize(ndimage.binary_dilation(mask, iterations=1))


def directed(a, b) -> float:
    """a의 뼈대 점에서 b 뼈대까지 평균 거리(FIT 한 변 비율)."""
    if not a.any() or not b.any():
        return 1.0
    return float(ndimage.distance_transform_edt(~b)[a].mean() / FIT)


def holes(mask) -> int:
    closed = ndimage.binary_closing(mask, iterations=1)
    bg, n = ndimage.label(~closed)
    border = set(np.unique(np.concatenate([bg[0], bg[-1], bg[:, 0], bg[:, -1]])))
    sizes = ndimage.sum(np.ones_like(bg), bg, range(1, n + 1))
    return sum(1 for k in range(1, n + 1) if k not in border and sizes[k - 1] >= 3)


def blobs(mask) -> int:
    return ndimage.label(ndimage.binary_dilation(mask, iterations=2), structure=np.ones((3, 3)))[1]


def tolerant_f1(a, b) -> float:
    da, db = ndimage.binary_dilation(a, iterations=3), ndimage.binary_dilation(b, iterations=3)
    p = (a & db).sum() / max(a.sum(), 1)
    r = (b & da).sum() / max(b.sum(), 1)
    return 0.0 if p + r == 0 else 2 * p * r / (p + r)


class Dino:
    def __init__(self):
        from transformers import AutoImageProcessor, AutoModel
        self.proc = AutoImageProcessor.from_pretrained("facebook/dinov2-small")
        self.model = AutoModel.from_pretrained("facebook/dinov2-small").eval()

    @torch.no_grad()
    def embed(self, masks):
        imgs = [Image.fromarray(np.where(m, 0, 255).astype(np.uint8)).convert("RGB").resize((224, 224)) for m in masks]
        out = []
        for i in range(0, len(imgs), 64):
            x = self.proc(images=imgs[i:i + 64], return_tensors="pt")
            cls = self.model(**x).last_hidden_state[:, 0]
            out.append(torch.nn.functional.normalize(cls, dim=-1))
        return torch.cat(out).numpy()


def auc(bad_scores, good_scores) -> float:
    """나쁜 조각이 좋은 조각보다 '더 나쁘게' 나올 확률(점수가 클수록 나쁨)."""
    if not bad_scores or not good_scores:
        return float("nan")
    wins = sum((b > g) + 0.5 * (b == g) for b in bad_scores for g in good_scores)
    return wins / (len(bad_scores) * len(good_scores))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ttf", type=Path)
    ap.add_argument("--name", default=None)
    ap.add_argument("--labels", type=Path, default=None)
    args = ap.parse_args()
    name = args.name or args.ttf.stem

    c = ss.collect(args.ttf)
    items = [(slot, ch, role, piece) for slot, cands in c.per_slot.items() for ch, role, ok, piece in cands
             if ok and piece.any()]
    ref = noto_jamo(sorted({ch for _, ch, _, _ in items}))
    items = [it for it in items if (it[1], it[2]) in ref]

    rows = []
    fitted = {}
    for slot, ch, role, piece in items:
        img = np.asarray(c.images[ch]) < ss.INK
        sy, sx = np.nonzero(img)
        py, px = np.nonzero(piece)
        rel = (px.ptp() + 1) * (py.ptp() + 1) / ((sx.ptp() + 1) * (sy.ptp() + 1))
        rmask, rrel, rbox = ref[ch, role]
        a, b = fit(piece), fit(rmask)
        fitted[slot, ch] = (a, b)
        ta, tb = thin(a), thin(b)
        rows.append({
            "slot": slot, "syllable": ch, "role": role,
            "miss": directed(tb, ta), "extra": directed(ta, tb), "f1_bad": 1 - tolerant_f1(a, b),
            "size": abs(np.log(rel / rrel)),
            "box": 1 - box_iou(relative_box(piece, img), rbox),
            "aspect": abs(np.log(aspect(piece) / aspect(rmask))),
            "holes": abs(holes(a) - holes(b)), "blobs": abs(blobs(a) - blobs(b)),
        })

    dino = Dino()
    ea = dino.embed([fitted[r["slot"], r["syllable"]][0] for r in rows])
    eb = dino.embed([fitted[r["slot"], r["syllable"]][1] for r in rows])
    for r, x, y in zip(rows, ea, eb):
        r["dino_bad"] = float(1 - x @ y)

    by_slot = collections.defaultdict(list)
    for r in rows:
        by_slot[r["slot"]].append(r)
    for slot, rs in by_slot.items():
        norm = {r["syllable"]: np.asarray(Image.fromarray(fitted[slot, r["syllable"]][0].astype(np.uint8) * 255)
                                         .resize((32, 32))) > 127 for r in rs}
        for r in rs:
            others = [m for s, m in norm.items() if s != r["syllable"]]
            a = norm[r["syllable"]]
            r["agree_bad"] = 1 - (np.mean([(a & m).sum() / max((a | m).sum(), 1) for m in others]) if others else 0.5)
        best = min(rs, key=lambda r: r["agree_bad"])
        for r in rs:
            r["representative"] = r is best

    run = ROOT / f"ml/runs/handwriting/verify_{name}"
    run.mkdir(parents=True, exist_ok=True)
    keys = ["miss", "extra", "f1_bad", "size", "box", "aspect", "holes", "blobs", "dino_bad", "agree_bad"]
    with open(run / "scores.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["slot", "syllable", "role", "representative", *keys])
        w.writeheader()
        for r in rows:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})

    # 검토 시트: 슬롯마다 [기준, 대표 조각, 출처 음절]. 슬롯 번호는 slots.csv 순서(정렬)와 같다.
    reps = {r["slot"]: r for r in rows if r["representative"]}
    order = sorted(c.missing)
    cell, cols = 64, 6
    sheet = Image.new("RGB", (cols * cell * 3, ((len(order) + cols - 1) // cols) * (cell + 14)), "white")
    draw = ImageDraw.Draw(sheet)
    label = ImageFont.truetype(str(guide.SOURCE), 11)
    for i, slot in enumerate(order):
        x, y = (i % cols) * cell * 3, (i // cols) * (cell + 14)
        r = reps.get(slot)
        if r:
            a, b = fitted[slot, r["syllable"]]
            for k, img in enumerate([np.where(b, 150, 255), np.where(a, 0, 255), np.asarray(c.images[r["syllable"]])]):
                sheet.paste(Image.fromarray(img.astype(np.uint8)).resize((cell - 4, cell - 4)), (x + k * cell + 2, y))
            draw.text((x + 2, y + cell - 3), f"{i} {slot} {r['syllable']}", font=label, fill=(0, 0, 0))
        else:
            draw.text((x + 2, y + cell // 2), f"{i} {slot} 후보 없음", font=label, fill=(220, 0, 0))
    sheet.save(run / "review.png")

    report = [f"조각 {len(rows)}개(깔끔한 후보 전체), 대표 {len(reps)}개"]
    if args.labels:
        bad = set(json.loads(args.labels.read_text()))
        rep_rows = [r for r in rows if r["representative"]]
        report.append(f"라벨: 대표 조각 중 틀린 것 {sum(r['slot'] in bad for r in rep_rows)}개")
        for k in keys:
            b = [r[k] for r in rep_rows if r["slot"] in bad]
            g = [r[k] for r in rep_rows if r["slot"] not in bad]
            ranks = sorted(rep_rows, key=lambda r: -r[k])
            top = {r["slot"] for r in ranks[:len(b)]}
            report.append(f"  {k:10s} AUC {auc(b, g):.3f}  상위 {len(b)}개 중 틀린 것 {len(top & bad)}개")
    (run / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report), f"\n→ {run}", sep="")


if __name__ == "__main__":
    main()
