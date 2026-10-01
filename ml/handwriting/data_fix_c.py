"""정정 C 일부: noonnu/777을 글자 단위로 다시 만들고, D1 중복을 뺀다.

noonnu/777은 참고 36자 중 7자의 글리프가 윤곽 0개라 DM-Font 렌더가 False를 반환하고,
to_tensor가 numpy 스칼라를 받아 폰트 전체가 예외로 삼켜졌다.
잉크가 있는 참고만 쓰고, 그 자모를 덮지 못하는 목표 글자는 건너뛴다.
"""
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import dmfont_try as dm
import slot_split as ss
import data_d2_d3 as d23

K = dm.kor
OUT = ROOT / "ml/runs/aux_data"
FONTS = ROOT / "datasets/handwriting_fonts/ttf"


def ink_refs(written: dict) -> tuple[dict, list[dict]]:
    good, bad = {}, []
    for ch, im in written.items():
        if isinstance(im, Image.Image):
            good[ch] = im
        else:
            bad.append({"char": ch, "reason": "glyph has no ink (render returned non-image)"})
    return good, bad


def covered(refs: dict) -> set[tuple[int, int]]:
    out = set()
    for ch in refs:
        out.update(enumerate(K.decompose(ch)))
    return out


def main():
    t0 = time.time()
    chars_info = json.loads((ROOT / "ml/splits/chars.json").read_text())
    ref_chars = chars_info["ref"]
    ks = dm.ks_x_1001()
    pool = [c for c in ks if c not in ref_chars]
    split = json.loads((ROOT / "ml/splits/maker_split.json").read_text())
    picked = random.Random(20260930).sample(split["train"], 200)
    if "noonnu/777" not in picked:
        raise SystemExit("noonnu/777 was not in the D2 200-font sample")
    # 이 폰트는 당시 예외로 통째로 빠져 저장된 글자가 없다. 150자는 이 시드로 다시 고른다.
    rng = random.Random(20260930)
    font = "noonnu/777"
    targets = d23.sample_balanced_chars(pool, 150, rng)
    print("targets", len(targets), "".join(targets[:12]))

    ttf = FONTS / "noonnu__777.ttf"
    ref_bytes = ss.subset_ttf(ttf, "".join(ref_chars))
    written_all = dm.render(ref_bytes)
    written, ref_fail = ink_refs(written_all)
    have = covered(written)
    print("refs kept", len(written), "dropped", [r["char"] for r in ref_fail])

    gen = dm.load_gen()
    usable = [ch for ch in targets if set(enumerate(K.decompose(ch))) <= have]
    skipped_chars = [{"char": ch, "reason": "ref glyphs do not cover components"} for ch in targets if ch not in usable]
    print("usable", len(usable), "uncovered", len(skipped_chars))
    out = dm.generate(gen, written, usable, batch=128) if usable else {}

    all_needed = list(set(usable + ref_chars))
    regions = ss.noto_regions(all_needed)

    d2_imgs, d2_labs = [], []
    clean_imgs, clean_labs = [], []
    fail_imgs, fail_labs = [], []
    synth_imgs, synth_labs = [], []
    char_errors = list(ref_fail) + skipped_chars

    for ch in usable:
        if ch not in out or not isinstance(out[ch], Image.Image):
            char_errors.append({"char": ch, "reason": "generate returned no image"})
            continue
        arr = np.asarray(out[ch], dtype=np.uint8)
        cho, jung, jong = K.decompose(ch)
        d2_imgs.append(arr)
        d2_labs.append({
            "font": font, "char": ch, "item_type": "syllable",
            "cho": int(cho), "jung": int(jung), "jong": int(jong),
            "generated_target": 1, "split": "D2",
        })
        if ch not in regions:
            char_errors.append({"char": ch, "reason": "no noto region"})
            continue
        try:
            masks = ss.role_masks(*regions[ch], arr)
            if masks is None:
                char_errors.append({"char": ch, "reason": "no ink"})
                continue
            _, pieces = ss.split(arr, masks)
            local = d23.local_clean_flags(arr, masks)
        except Exception as e:
            char_errors.append({"char": ch, "reason": str(e)})
            continue
        syllable_ink = int((arr < 128).sum())
        source_index_local = len(d2_imgs) - 1  # 이 폰트 배치 안 번호. 합칠 때 다시 매긴다.
        for r_idx, (role, ok, piece) in enumerate(zip("LVT", local, pieces)):
            p_ink = int(piece.sum())
            if p_ink < 6:
                continue
            base = {
                "font": font, "char": ch, "item_type": "piece", "role": role,
                "cho": int(cho), "jung": int(jung), "jong": int(jong),
                "target_jamo_role": role, "target_jamo_id": int([cho, jung, jong][r_idx]),
                "source_index": source_index_local,
            }
            if ok:
                clean_imgs.append(d23.piece_to_image(piece))
                clean_labs.append({**base, "heuristic_clean": True, "label_kind": "heuristic_clean"})
                if rng.random() < 0.40:
                    corrupted = d23.create_corrupted_piece(piece, rng)
                    if corrupted is not None:
                        synth_imgs.append(corrupted)
                        synth_labs.append({**base, "heuristic_clean": False, "label_kind": "broken_by_construction"})
            elif p_ink <= 0.90 * syllable_ink:
                fail_imgs.append(d23.piece_to_image(piece))
                fail_labs.append({**base, "heuristic_clean": False, "label_kind": "heuristic_fail"})

    report = {
        "font": font,
        "cause": "7 reference glyphs have zero contours, so FontProcessor.render returns False and to_tensor gets a numpy scalar",
        "empty_ref_chars": [r["char"] for r in ref_fail],
        "d2_added": len(d2_imgs),
        "targets_requested": len(targets),
        "char_errors": char_errors,
        "pieces": {
            "heuristic_clean": len(clean_labs),
            "heuristic_fail": len(fail_labs),
            "broken_by_construction": len(synth_labs),
        },
        "elapsed_sec": round(time.time() - t0, 1),
    }
    np.savez_compressed(OUT / "noonnu777_d2.npz", images=np.stack(d2_imgs) if d2_imgs else np.zeros((0, 128, 128), np.uint8))
    (OUT / "noonnu777_d2_labels.json").write_text(json.dumps(d2_labs, ensure_ascii=False, indent=1), encoding="utf-8")
    pieces = clean_imgs + fail_imgs + synth_imgs
    plabs = clean_labs + fail_labs + synth_labs
    if pieces:
        np.savez_compressed(OUT / "noonnu777_d3.npz", images=np.stack(pieces))
    (OUT / "noonnu777_d3_labels.json").write_text(json.dumps(plabs, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "noonnu777_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in report if k != "char_errors"}, ensure_ascii=False, indent=2))
    print("char_errors", len(char_errors))


if __name__ == "__main__":
    main()
