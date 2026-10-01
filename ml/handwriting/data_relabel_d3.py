"""저장된 D2 음절에서 D3 조각을 다시 붙인다. DM-Font 재생성을 하지 않는다.

- 각 조각의 source_index는 d2_images.npz의 음절 번호다.
- heuristic_clean / heuristic_fail은 역할별 자동 판정이다. split()이 옆 역할까지 한꺼번에 불량으로 두는 조건은 쓰지 않는다.
- broken_by_construction만 인위 훼손이다.
- 3:1로 자르지 않고, 증강을 켜지 않는다.
"""
import json
import random
import sys
import time
import types
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "scripts"))
# dmfont_try는 torch·sconf가 필요하다. 조각 재부착에는 쓰지 않는다.
sys.modules.setdefault("dmfont_try", types.ModuleType("dmfont_try"))
sys.modules["dmfont_try"].kor = object()

import slot_split as ss  # noqa: E402
import data_d2_d3 as d23  # noqa: E402

OUT = ROOT / "ml/runs/aux_data"
README = (
    "heuristic_clean / heuristic_fail 은 역할별 자동 판정(그 구역에 85% 이상)이며 정답이 아니다. "
    "옆 역할이 비었다고 이 조각을 깨짐으로 두지 않는다. "
    "깨짐이 확실한 것은 label_kind=broken_by_construction 뿐이다. "
    "source_index는 d2_images.npz의 원본 음절 번호다. "
    "입력으로 음절 이미지를 쓸지 조각 이미지를 쓸지는 학습 쪽이 정한다.\n"
)


def main():
    t0 = time.time()
    d2 = np.load(OUT / "d2_images.npz")["images"]
    labels = json.loads((OUT / "d2_labels.json").read_text())
    if len(d2) != len(labels):
        raise SystemExit(f"d2 images {len(d2)} != labels {len(labels)}")

    chars = sorted({lab["char"] for lab in labels})
    print(f"syllables {len(d2)}, unique chars {len(chars)}")
    regions = ss.noto_regions(chars)
    print(f"regions {len(regions)}")

    rng = random.Random(20260930)
    clean_imgs, clean_labs = [], []
    fail_imgs, fail_labs = [], []
    synth_imgs, synth_labs = [], []
    global_clean = global_fail = 0
    skipped = []

    for i, lab in enumerate(labels):
        ch = lab["char"]
        arr = d2[i]
        if ch not in regions:
            skipped.append({"source_index": i, "char": ch, "reason": "no noto region"})
            continue
        try:
            masks = ss.role_masks(*regions[ch], arr)
            if masks is None:
                skipped.append({"source_index": i, "char": ch, "reason": "no ink"})
                continue
            global_flags, pieces = ss.split(arr, masks)
            local_flags = d23.local_clean_flags(arr, masks)
        except Exception as e:
            skipped.append({"source_index": i, "char": ch, "font": lab["font"], "reason": str(e)})
            continue

        syllable_ink = int((arr < 128).sum())
        cho, jung, jong = int(lab["cho"]), int(lab["jung"]), int(lab["jong"])
        for r_idx, (role, g_ok, ok, piece) in enumerate(zip("LVT", global_flags, local_flags, pieces)):
            p_ink = int(piece.sum())
            if p_ink < 6:
                continue
            if g_ok:
                global_clean += 1
            elif p_ink <= 0.90 * syllable_ink:
                global_fail += 1
            base = {
                "font": lab["font"],
                "char": ch,
                "item_type": "piece",
                "role": role,
                "cho": cho,
                "jung": jung,
                "jong": jong,
                "target_jamo_role": role,
                "target_jamo_id": [cho, jung, jong][r_idx],
                "source_index": i,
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

        if (i + 1) % 5000 == 0:
            print(f"[{i+1}/{len(labels)}] clean {len(clean_imgs)} fail {len(fail_imgs)} synth {len(synth_imgs)}")

    broken_imgs = fail_imgs + synth_imgs
    broken_labs = fail_labs + synth_labs
    all_imgs = clean_imgs + broken_imgs
    all_labs = clean_labs + broken_labs

    def save(name, imgs, labs):
        np.savez_compressed(OUT / f"{name}_images.npz", images=np.stack(imgs))
        (OUT / f"{name}_labels.json").write_text(json.dumps(labs, ensure_ascii=False, indent=1), encoding="utf-8")

    save("d3_clean", clean_imgs, clean_labs)
    save("d3", broken_imgs, broken_labs)
    save("d3_all_pieces", all_imgs, all_labs)
    (OUT / "README.txt").write_text(README, encoding="utf-8")
    meta = {
        "augmented": False,
        "subsampled_3_to_1": False,
        "clean_rule": "per-role TOUCH 0.15 PURE 0.85; split() every_role not used",
        "heuristic_clean": len(clean_labs),
        "heuristic_fail": len(fail_labs),
        "broken_by_construction": len(synth_labs),
        "global_rule_clean_full": global_clean,
        "global_rule_fail_full": global_fail,
        "previous_saved_after_3_to_1": {
            "heuristic_called_clean": 44060,
            "real_split_failure": 9484,
            "synthetic_corruption": 5203,
        },
        "skipped_syllables": len(skipped),
        "elapsed_sec": round(time.time() - t0, 1),
    }
    (OUT / "d3_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "d3_skipped.json").write_text(json.dumps(skipped, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
