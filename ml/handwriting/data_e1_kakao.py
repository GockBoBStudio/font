"""카카오 두 폰트의 부품 참조 음절은 KS X 1001 밖에 있다. 그 음절만 E1에 보탠다."""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "experiments/composition-level"))
import dmfont_try as dm
import slot_split as ss
import data_d2_d3 as d23
import data_e1 as e1
from vg_measure import composite_parts

OUT = ROOT / "ml/runs/aux_data"
FONTS = ["manual/kakao/카카오작은글씨", "manual/kakao/카카오큰글씨"]


def non_ks() -> list[str]:
    out = []
    for cp in range(0xAC00, 0xD7A4):
        ch = chr(cp)
        try:
            if len(ch.encode("euc-kr")) != 2:
                out.append(ch)
        except UnicodeEncodeError:
            out.append(ch)
    return out


def main():
    ref_chars = json.loads((ROOT / "ml/splits/chars.json").read_text())["ref"]
    chars = non_ks()
    print("non-ks", len(chars), flush=True)
    regions = ss.noto_regions(chars)
    print("regions", len(regions), flush=True)
    gen = dm.load_gen()
    syl = list(np.load(OUT / "e1_syllables.npz")["images"])
    syl_labs = json.loads((OUT / "e1_syllable_labels.json").read_text())
    pieces = list(np.load(OUT / "e1_images.npz")["images"])
    piece_labs = json.loads((OUT / "e1_labels.json").read_text())
    skipped = json.loads((OUT / "e1_skipped.json").read_text())
    # 이전에 카카오 KS 음절을 '부품 아님'으로 넣은 줄은 이유만 남기고, 이번 건너뜀을 뒤에 붙인다.
    base_skip = len(skipped)
    # 멱등: 이미 저장된 (폰트, 글자)는 다시 만들지 않는다(재실행하면 같은 음절이 두 번 붙는다).
    done = {(lab["font"], lab["char"]) for lab in syl_labs}

    for font_id in FONTS:
        path = e1.FONTS_DIR / f"{font_id.replace('/', '__')}.ttf"
        ft = TTFont(str(path))
        gs = ft.getGlyphSet()
        written = {}
        for ch, im in dm.render(ss.subset_ttf(path, "".join(ref_chars))).items():
            if isinstance(im, Image.Image):
                written[ch] = im
            else:
                skipped.append({"font": font_id, "char": ch, "reason": "ref glyph has no ink"})
        have = set()
        for ch in written:
            have.update(enumerate(dm.kor.decompose(ch)))
        targets = []
        for ch in chars:
            if (font_id, ch) in done:
                continue
            if not set(enumerate(dm.kor.decompose(ch))) <= have:
                skipped.append({"font": font_id, "char": ch, "reason": "refs do not cover components"})
                continue
            if not composite_parts(ft, gs, ch):
                skipped.append({"font": font_id, "char": ch, "reason": "not a composite glyph"})
                continue
            targets.append(ch)
        print(font_id, "targets", len(targets), flush=True)
        out = dm.generate(gen, written, targets, batch=128)
        made = 0
        for ch in targets:
            im = out.get(ch)
            if not isinstance(im, Image.Image):
                skipped.append({"font": font_id, "char": ch, "reason": "generate returned no image"})
                continue
            if ch not in regions:
                skipped.append({"font": font_id, "char": ch, "reason": "no noto region"})
                continue
            arr = np.asarray(im, np.uint8)
            parts = composite_parts(ft, gs, ch)
            try:
                masks = ss.role_masks(*regions[ch], arr)
                if masks is None:
                    skipped.append({"font": font_id, "char": ch, "reason": "no ink"})
                    continue
                _flags, got = ss.split(arr, masks)
            except Exception as e:
                skipped.append({"font": font_id, "char": ch, "reason": str(e)})
                continue
            cho, jung, jong = dm.kor.decompose(ch)
            source = len(syl)
            syl.append(arr)
            syl_labs.append({"font": font_id, "char": ch, "item_type": "syllable", "cho": int(cho), "jung": int(jung), "jong": int(jong)})
            made += 1
            for r_idx, (role, piece) in enumerate(zip("LVT", got)):
                if int(piece.sum()) < 6:
                    # 조각이 사라진 것도 실패다. 조용히 버리면 실패율이 낮게 나온다.
                    skipped.append({"font": font_id, "char": ch, "role": role, "reason": "piece vanished (ink < 6px)"})
                    continue
                f1 = e1.overlap_f1(gs, parts, r_idx, piece, arr)
                if f1 is None:
                    continue
                pieces.append(d23.piece_to_image(piece))
                piece_labs.append({
                    "font": font_id, "char": ch, "item_type": "piece", "role": role,
                    "cho": int(cho), "jung": int(jung), "jong": int(jong),
                    "target_jamo_role": role, "target_jamo_id": int([cho, jung, jong][r_idx]),
                    "source_index": source, "overlap_f1": f1,
                    "auto_label": "broken" if f1 < 0.5 else "clean",
                })
        print("  made", made, "pieces", len(piece_labs), flush=True)

    np.savez_compressed(OUT / "e1_syllables.npz", images=np.stack(syl))
    (OUT / "e1_syllable_labels.json").write_text(json.dumps(syl_labs, ensure_ascii=False), encoding="utf-8")
    np.savez_compressed(OUT / "e1_images.npz", images=np.stack(pieces))
    (OUT / "e1_labels.json").write_text(json.dumps(piece_labs, ensure_ascii=False), encoding="utf-8")
    (OUT / "e1_skipped.json").write_text(json.dumps(skipped, ensure_ascii=False), encoding="utf-8")
    by_role, by_font = {}, {}
    broken = 0
    for lab in piece_labs:
        slot = by_role.setdefault(lab["role"], {"n": 0, "broken": 0})
        slot["n"] += 1
        slot["broken"] += lab["auto_label"] == "broken"
        font_slot = by_font.setdefault(lab["font"], {"n": 0, "broken": 0})
        font_slot["n"] += 1
        font_slot["broken"] += lab["auto_label"] == "broken"
        broken += lab["auto_label"] == "broken"
    summary = {
        "syllables": len(syl_labs),
        "pieces": len(piece_labs),
        "broken": broken,
        "by_role": by_role,
        "by_font": by_font,
        "skipped_added": len(skipped) - base_skip,
    }
    (OUT / "e1_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
