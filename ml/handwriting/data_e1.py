"""E1 평가 세트. 부품 참조 test 폰트 5종으로 공개 DM-Font 음절을 만들고 조각을 뗀다.

val 폰트는 vg_measure.is_composite_font 가 0.8 미만이면 넣지 않는다.
겹침은 폰트 부품 윤곽을 생성 음절의 잉크 상자에 올려 score() (64칸, 한 칸 허용 F1)로 잰다.
0.5 미만은 auto_label=broken. 이 라벨은 참고용이다.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "experiments/composition-level"))
import dmfont_try as dm
import slot_split as ss
import data_d2_d3 as d23
from compound_finals import score, signed_area
from vg_measure import composite_parts, is_composite_font, piece_contours

OUT = ROOT / "ml/runs/aux_data"
FONTS_DIR = ROOT / "datasets/handwriting_fonts/ttf"
TEST_FONTS = [
    "noonnu/1765",
    "noonnu/887",
    "noonnu/1687",
    "manual/kakao/카카오작은글씨",
    "manual/kakao/카카오큰글씨",
]


def to64(mask: np.ndarray) -> np.ndarray:
    im = Image.fromarray(np.where(mask, np.uint8(255), np.uint8(0)))
    return np.asarray(im.resize((64, 64), Image.NEAREST)) > 127


def overlap_f1(gs, parts, role_index: int, piece: np.ndarray, ai: np.ndarray) -> float | None:
    if role_index >= len(parts):
        return None
    all_c = []
    for name, transform in parts:
        all_c.extend(piece_contours(gs, name, transform))
    xs = [x for c in all_c for x, _y in c]
    ys = [y for c in all_c for _x, y in c]
    if not xs or max(xs) <= min(xs) or max(ys) <= min(ys):
        return 0.0
    fx0, fx1, fy0, fy1 = min(xs), max(xs), min(ys), max(ys)
    ink_y, ink_x = np.nonzero(ai < 128)
    if len(ink_x) == 0:
        return 0.0
    ax0, ax1 = int(ink_x.min()), int(ink_x.max())
    ay0, ay1 = int(ink_y.min()), int(ink_y.max())
    comp = piece_contours(gs, parts[role_index][0], parts[role_index][1])
    acc = np.zeros((128, 128), np.int32)
    for c in comp:
        if len(c) < 3:
            continue
        poly = []
        for x, y in c:
            px = ax0 + (x - fx0) / (fx1 - fx0) * max(ax1 - ax0, 1)
            py = ay0 + (fy1 - y) / (fy1 - fy0) * max(ay1 - ay0, 1)
            poly.append((px, py))
        img = Image.new("L", (128, 128), 0)
        ImageDraw.Draw(img).polygon(poly, fill=1)
        acc += np.asarray(img, np.int32) * (1 if signed_area(c) > 0 else -1)
    return float(score(to64(piece), to64(acc != 0)))


def val_composite() -> list[dict]:
    split = json.loads((ROOT / "ml/splits/maker_split.json").read_text())
    rows = []
    for s in split["val"]:
        path = FONTS_DIR / f"{s.replace('/', '__')}.ttf"
        if not path.exists():
            rows.append({"font": s, "ratio": None, "reason": "missing file"})
            continue
        font = TTFont(str(path))
        ratio = float(is_composite_font(font, font.getGlyphSet()))
        rows.append({"font": s, "ratio": round(ratio, 3), "include": ratio >= 0.8})
    return rows


def main():
    t0 = time.time()
    val_rows = val_composite()
    extra = [r["font"] for r in val_rows if r.get("include")]
    print("val composite included", extra)
    fonts = TEST_FONTS + extra
    ref_chars = json.loads((ROOT / "ml/splits/chars.json").read_text())["ref"]
    ks = dm.ks_x_1001()
    regions = ss.noto_regions([c for c in ks])
    print("regions", len(regions))
    gen = dm.load_gen()

    syl_imgs, syl_labs = [], []
    piece_imgs, piece_labs = [], []
    skipped = []

    for font_id in fonts:
        path = FONTS_DIR / f"{font_id.replace('/', '__')}.ttf"
        if not path.exists():
            skipped.append({"font": font_id, "reason": "missing file"})
            continue
        ft = TTFont(str(path))
        gs = ft.getGlyphSet()
        written_all = dm.render(ss.subset_ttf(path, "".join(ref_chars)))
        written = {}
        for ch, im in written_all.items():
            if isinstance(im, Image.Image):
                written[ch] = im
            else:
                skipped.append({"font": font_id, "char": ch, "reason": "ref glyph has no ink"})
        have = set()
        for ch in written:
            have.update(enumerate(dm.kor.decompose(ch)))
        targets = []
        for ch in ks:
            if ch in ref_chars:
                continue
            if not set(enumerate(dm.kor.decompose(ch))) <= have:
                skipped.append({"font": font_id, "char": ch, "reason": "refs do not cover components"})
                continue
            parts = composite_parts(ft, gs, ch)
            if not parts:
                skipped.append({"font": font_id, "char": ch, "reason": "not a composite glyph"})
                continue
            targets.append(ch)
        print(f"{font_id} targets {len(targets)} refs {len(written)}", flush=True)
        if not targets:
            continue
        out = dm.generate(gen, written, targets, batch=128)
        made = 0
        for ch in targets:
            im = out.get(ch)
            if not isinstance(im, Image.Image):
                skipped.append({"font": font_id, "char": ch, "reason": "generate returned no image"})
                continue
            arr = np.asarray(im, np.uint8)
            parts = composite_parts(ft, gs, ch)
            if ch not in regions:
                skipped.append({"font": font_id, "char": ch, "reason": "no noto region"})
                continue
            try:
                masks = ss.role_masks(*regions[ch], arr)
                if masks is None:
                    skipped.append({"font": font_id, "char": ch, "reason": "no ink"})
                    continue
                _flags, pieces = ss.split(arr, masks)
            except Exception as e:
                skipped.append({"font": font_id, "char": ch, "reason": str(e)})
                continue
            cho, jung, jong = dm.kor.decompose(ch)
            source = len(syl_imgs)
            syl_imgs.append(arr)
            syl_labs.append({
                "font": font_id, "char": ch, "item_type": "syllable",
                "cho": int(cho), "jung": int(jung), "jong": int(jong),
            })
            made += 1
            for r_idx, (role, piece) in enumerate(zip("LVT", pieces)):
                if int(piece.sum()) < 6:
                    continue
                f1 = overlap_f1(gs, parts, r_idx, piece, arr)
                if f1 is None:
                    continue
                piece_imgs.append(d23.piece_to_image(piece))
                piece_labs.append({
                    "font": font_id, "char": ch, "item_type": "piece", "role": role,
                    "cho": int(cho), "jung": int(jung), "jong": int(jong),
                    "target_jamo_role": role,
                    "target_jamo_id": int([cho, jung, jong][r_idx]),
                    "source_index": source,
                    "overlap_f1": round(f1, 4),
                    "auto_label": "broken" if f1 < 0.5 else "clean",
                })
        print(f"  made {made} pieces {len(piece_labs)}", flush=True)

    np.savez_compressed(OUT / "e1_syllables.npz", images=np.stack(syl_imgs))
    (OUT / "e1_syllable_labels.json").write_text(json.dumps(syl_labs, ensure_ascii=False), encoding="utf-8")
    np.savez_compressed(OUT / "e1_images.npz", images=np.stack(piece_imgs))
    (OUT / "e1_labels.json").write_text(json.dumps(piece_labs, ensure_ascii=False), encoding="utf-8")
    (OUT / "e1_skipped.json").write_text(json.dumps(skipped, ensure_ascii=False), encoding="utf-8")
    by_role = {}
    for lab in piece_labs:
        slot = by_role.setdefault(lab["role"], {"n": 0, "broken": 0})
        slot["n"] += 1
        slot["broken"] += lab["auto_label"] == "broken"
    summary = {
        "val_composite": val_rows,
        "fonts": fonts,
        "syllables": len(syl_labs),
        "pieces": len(piece_labs),
        "broken": sum(1 for lab in piece_labs if lab["auto_label"] == "broken"),
        "by_role": by_role,
        "elapsed_sec": round(time.time() - t0, 1),
    }
    (OUT / "e1_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "e1_meta.json").write_text(json.dumps({"augmented": False}, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
