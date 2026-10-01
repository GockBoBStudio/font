"""D2(생성 이미지) 및 D3(정상 조각 및 깨진 조각) 데이터셋 생성 스크립트 (개선판)

리뷰 반영 사항:
1. [높음] 역할별로 구역에 85% 이상 들어간 조각을 긍정 예시로 수집한다.
   split()의 전역 조건(한 역할이 비면 모든 역할을 불량)은 쓰지 않는다. 옆 역할이 붙었어도 이 조각이 온전하면 긍정이다.
2. [중간] 잘라내기 범위를 [0, 128]로 clamp하고, 잉크가 의미 있게(20%~85%) 감소했는지 엄격히 검증.
   -> 변형되지 않았거나 완전히 사라진 불량 예시를 배제하여 깨진 조각 데이터 오염 방지.
3. 정상:깨짐 비율은 맞추지 않는다. 자른 개수 조절은 학습 쪽이 한다.
"""
import argparse
import collections
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
from scipy import ndimage
import torch
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import dmfont_try as dm
import slot_split as ss
from data_augment import augment_image

K = dm.kor
FONTS_DIR = ROOT / "datasets/handwriting_fonts/ttf"
OUT_DIR = ROOT / "ml/runs/aux_data"


def sample_balanced_chars(pool: list[str], n: int, rng: random.Random) -> list[str]:
    by = {}
    for ch in pool:
        for r, i in enumerate(K.decompose(ch)):
            by.setdefault((r, i), []).append(ch)
    keys = list(by)
    selected = set()
    for _ in range(n * 2):
        k = rng.choice(keys)
        selected.add(rng.choice(by[k]))
        if len(selected) >= n:
            break
    return list(selected)[:n]


def create_corrupted_piece(piece_mask: np.ndarray, rng: random.Random) -> np.ndarray | None:
    """정상 조각(boolean mask)을 인위적으로 훼손하여 유효한 깨진 조각(uint8 128x128)을 반환.

    - 음수 인덱스 방지: 모든 좌표는 [0, 128]로 클램프
    - 유효성 검증: 잉크 감소율 20%~85%, 잔여 픽셀 6개 이상. 만족 못하면 None 반환.
    """
    orig_ink = int(piece_mask.sum())
    if orig_ink < 15:
        return None

    ys, xs = np.nonzero(piece_mask)
    min_x, max_x = int(xs.min()), int(xs.max())
    min_y, max_y = int(ys.min()), int(ys.max())
    w = max_x - min_x + 1
    h = max_y - min_y + 1

    for _ in range(5):  # 최대 5회 시도
        corrupted = piece_mask.copy()
        mode = rng.choice(["half_x", "half_y", "erode", "cutout"])

        if mode == "half_x":
            mid_x = (min_x + max_x) // 2
            if rng.random() < 0.5:
                corrupted[:, mid_x:] = False
            else:
                corrupted[:, :mid_x] = False

        elif mode == "half_y":
            mid_y = (min_y + max_y) // 2
            if rng.random() < 0.5:
                corrupted[mid_y:, :] = False
            else:
                corrupted[:mid_y, :] = False

        elif mode == "erode":
            struct = ndimage.generate_binary_structure(2, 1)
            iters = rng.choice([1, 2, 3])
            eroded = ndimage.binary_erosion(corrupted, structure=struct, iterations=iters)
            corrupted = eroded

        elif mode == "cutout":
            cx = rng.randint(min_x, max_x)
            cy = rng.randint(min_y, max_y)
            rx = max(2, w // 3)
            ry = max(2, h // 3)
            x0 = max(0, min(128, cx - rx))
            x1 = max(0, min(128, cx + rx + 1))
            y0 = max(0, min(128, cy - ry))
            y1 = max(0, min(128, cy + ry + 1))
            corrupted[y0:y1, x0:x1] = False

        new_ink = int(corrupted.sum())
        reduction = (orig_ink - new_ink) / orig_ink

        # 잉크가 20%~85% 사이로 의미 있게 줄었고 잔여 픽셀이 6개 이상이어야 함
        if 0.20 <= reduction <= 0.85 and new_ink >= 6:
            return np.where(corrupted, np.uint8(0), np.uint8(255))

    return None


def piece_to_image(piece_mask: np.ndarray) -> np.ndarray:
    return np.where(piece_mask, np.uint8(0), np.uint8(255))


def local_clean_flags(img: np.ndarray, masks: list[np.ndarray]) -> list[bool]:
    """역할마다 깔끔한지. `slot_split.split`과 같은 덩어리 규칙이되 전역 조건은 빼었다.

    split()은 어느 역할이든 덩어리를 못 받으면 모든 역할을 불량으로 한다. 초·중성이 붙었어도
    종성 조각이 자기 구역에 85% 이상이면 종성은 불량이 아니다. 상수(INK 128, TOUCH 0.15, PURE 0.85,
    MIN_PIXELS 6)는 slot_split.py와 같다.
    """
    ink = img < ss.INK
    labels, n = ndimage.label(ink, structure=np.ones((3, 3)))
    if n == 0:
        return [False] * len(masks)
    sizes = np.atleast_1d(np.asarray(ndimage.sum(ink, labels, np.arange(1, n + 1)), dtype=np.float64))
    comps = [labels == k + 1 for k in range(n) if float(sizes[k]) >= ss.MIN_PIXELS]
    fractions = [[float((c & m).sum()) / float(c.sum()) for m in masks] for c in comps]
    flags = []
    for r in range(len(masks)):
        touching = [f for f in fractions if f[r] >= ss.TOUCH]
        flags.append(bool(touching) and all(f[r] >= ss.PURE for f in touching))
    return flags


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--num-fonts", type=int, default=200)
    parser.add_argument("--chars-per-font", type=int, default=150)
    parser.add_argument("--seed", type=int, default=20260930)
    parser.add_argument("--augment", action="store_true", help="D4 증강 적용 여부")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)

    split = json.loads((ROOT / "ml/splits/maker_split.json").read_text())
    chars_info = json.loads((ROOT / "ml/splits/chars.json").read_text())
    ref_chars = chars_info["ref"]
    ks = dm.ks_x_1001()
    candidate_pool = [c for c in ks if c not in ref_chars]

    # train 폰트 중 200종 선택
    train_fonts = split["train"]
    selected_fonts = rng.sample(train_fonts, min(args.num_fonts, len(train_fonts)))
    selected_fonts.sort()
    print(f"[D2/D3 Enhanced] Selected {len(selected_fonts)} train fonts")

    # Noto regions 계산
    all_needed_chars = list(set(candidate_pool + ref_chars))
    print(f"Computing Noto regions for {len(all_needed_chars)} syllables...")
    regions_map = ss.noto_regions(all_needed_chars)
    print(f"Noto regions computed: {len(regions_map)} valid syllables")

    print("Loading DM-Font generator...")
    gen = dm.load_gen()

    d2_syllable_images = []
    d2_syllable_labels = []

    clean_piece_images = []
    clean_piece_labels = []

    broken_piece_images = []
    broken_piece_labels = []
    d3_real_fail = 0
    d3_synth_fail = 0
    skipped = []

    t0 = time.time()
    for idx, s in enumerate(selected_fonts):
        ttf_path = FONTS_DIR / f"{s.replace('/', '__')}.ttf"
        if not ttf_path.exists():
            skipped.append({"font": s, "reason": "font not found"})
            continue

        try:
            # 1. 36자 렌더링
            ref_ttf = ss.subset_ttf(ttf_path, "".join(ref_chars))
            written = dm.render(ref_ttf)
            if len(written) < 36:
                skipped.append({"font": s, "reason": f"written refs < 36 ({len(written)})"})
                continue

            # 2. 폰트당 고르게 150자 생성
            targets = sample_balanced_chars(candidate_pool, args.chars_per_font, rng)
            out = dm.generate(gen, written, targets, batch=128)

            for ch in targets:
                if ch not in out:
                    continue
                im = out[ch]
                if not isinstance(im, Image.Image):
                    skipped.append({"font": s, "char": ch, "reason": f"render/generate returned {type(im).__name__}"})
                    continue
                arr = np.asarray(im, dtype=np.uint8)
                if args.augment:
                    arr = augment_image(arr, rng=rng)

                cho, jung, jong = K.decompose(ch)
                source_index = len(d2_syllable_images)
                d2_syllable_images.append(arr)
                d2_syllable_labels.append({
                    "font": s,
                    "char": ch,
                    "item_type": "syllable",
                    "cho": int(cho),
                    "jung": int(jung),
                    "jong": int(jong),
                    "generated_target": 1,
                    "split": "D2",
                })

                # 조각 분할 (slot_split)
                if ch in regions_map:
                    masks = ss.role_masks(*regions_map[ch], arr)
                    if masks is not None:
                        _, pieces = ss.split(arr, masks)
                        local_flags = local_clean_flags(arr, masks)
                        roles = "LVT"[: len(local_flags)]
                        syllable_ink = (arr < 128).sum()

                        for r_idx, (role, ok, piece) in enumerate(zip(roles, local_flags, pieces)):
                            p_ink = int(piece.sum())
                            if p_ink < 6:
                                continue

                            target_jamo_id = int([cho, jung, jong][r_idx])

                            base = {
                                "font": s,
                                "char": ch,
                                "item_type": "piece",
                                "role": role,
                                "cho": int(cho),
                                "jung": int(jung),
                                "jong": int(jong),
                                "target_jamo_role": role,
                                "target_jamo_id": target_jamo_id,
                                "source_index": source_index,
                            }
                            if ok:
                                clean_img = piece_to_image(piece)
                                if args.augment:
                                    clean_img = augment_image(clean_img, rng=rng)
                                clean_piece_images.append(clean_img)
                                clean_piece_labels.append({
                                    **base,
                                    "heuristic_clean": True,
                                    "label_kind": "heuristic_clean",
                                })

                                if rng.random() < 0.40:
                                    corrupted_img = create_corrupted_piece(piece, rng)
                                    if corrupted_img is not None:
                                        if args.augment:
                                            corrupted_img = augment_image(corrupted_img, rng=rng)
                                        broken_piece_images.append(corrupted_img)
                                        broken_piece_labels.append({
                                            **base,
                                            "heuristic_clean": False,
                                            "label_kind": "broken_by_construction",
                                        })
                                        d3_synth_fail += 1

                            elif p_ink <= 0.90 * syllable_ink:
                                # 이 역할만 자동 판정으로 불량. 다른 역할이 비어서 전역 판정이 떨어진 경우는 여기 오지 않는다.
                                fail_img = piece_to_image(piece)
                                if args.augment:
                                    fail_img = augment_image(fail_img, rng=rng)
                                broken_piece_images.append(fail_img)
                                broken_piece_labels.append({
                                    **base,
                                    "heuristic_clean": False,
                                    "label_kind": "heuristic_fail",
                                })
                                d3_real_fail += 1

        except Exception as e:
            skipped.append({"font": s, "reason": str(e)})

        if (idx + 1) % 25 == 0 or (idx + 1) == len(selected_fonts):
            elapsed = time.time() - t0
            print(f"[{idx+1}/{len(selected_fonts)}] D2: {len(d2_syllable_images)}, Clean pieces: {len(clean_piece_images)}, Broken: {len(broken_piece_images)} (real={d3_real_fail}, synth={d3_synth_fail}) | {elapsed:.1f}s")

    print(f"\n[Collected, no 3:1 cut] Clean Pieces: {len(clean_piece_images)}, Broken Pieces: {len(broken_piece_images)}")

    # D3 데이터셋 = 깨끗한 조각(긍정) + 깨진 조각(부정)을 모두 담는 통합 조각 데이터셋
    # 또는 d3_images.npz는 깨진 조각, d3_clean_images.npz는 깨끗한 조각으로 저장하거나 d3_all_pieces로 저장
    # 사용자 명세: "D3 깨진 조각(부정 예시): ... 라벨은 '깨짐'. 정상:깨짐 비율은 약 3:1."
    # - d2_images.npz: 생성 음절. 조각 라벨의 source_index가 이 배열 번호다.
    # - d3_clean_*: label_kind=heuristic_clean (역할별 자동 판정, 정답 아님)
    # - d3_images.npz: heuristic_fail 과 broken_by_construction
    # - d3_all_pieces_*: 위를 합친 것. 3:1로 자르지 않는다.

    d2_np = np.stack(d2_syllable_images, axis=0)
    broken_np = np.stack(broken_piece_images, axis=0)
    clean_p_np = np.stack(clean_piece_images, axis=0)

    # 1. D2 저장
    np.savez_compressed(OUT_DIR / "d2_images.npz", images=d2_np)
    (OUT_DIR / "d2_labels.json").write_text(json.dumps(d2_syllable_labels, ensure_ascii=False, indent=1), encoding="utf-8")

    # 2. D3 깨진 조각 저장
    np.savez_compressed(OUT_DIR / "d3_images.npz", images=broken_np)
    (OUT_DIR / "d3_labels.json").write_text(json.dumps(broken_piece_labels, ensure_ascii=False, indent=1), encoding="utf-8")

    # 3. D3_clean 정상 조각 저장 (리뷰 권고사항 충족)
    np.savez_compressed(OUT_DIR / "d3_clean_images.npz", images=clean_p_np)
    (OUT_DIR / "d3_clean_labels.json").write_text(json.dumps(clean_piece_labels, ensure_ascii=False, indent=1), encoding="utf-8")

    # 4. 통합 조각 데이터셋 (Piece Level Dataset: Clean + Broken)
    all_pieces_np = np.concatenate([clean_p_np, broken_np], axis=0)
    all_pieces_labels = clean_piece_labels + broken_piece_labels
    np.savez_compressed(OUT_DIR / "d3_all_pieces_images.npz", images=all_pieces_np)
    (OUT_DIR / "d3_all_pieces_labels.json").write_text(json.dumps(all_pieces_labels, ensure_ascii=False, indent=1), encoding="utf-8")

    summary = {
        "num_fonts_selected": len(selected_fonts),
        "d2_syllables": len(d2_syllable_images),
        "d3_clean_pieces": len(clean_piece_images),
        "d3_broken_pieces": len(broken_piece_images),
        "d3_heuristic_fail": sum(1 for l in broken_piece_labels if l.get("label_kind") == "heuristic_fail"),
        "d3_broken_by_construction": sum(1 for l in broken_piece_labels if l.get("label_kind") == "broken_by_construction"),
        "augmented": bool(args.augment),
        "clean_rule": "per-role PURE, not split() every_role",
        "subsampled_3_to_1": False,
        "skipped_fonts": skipped,
        "elapsed_sec": round(time.time() - t0, 1),
    }
    (OUT_DIR / "d2_d3_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[Complete D2/D3 Enhanced] D2 Syllables={len(d2_syllable_images)}, Clean Pieces={len(clean_piece_images)}, Broken Pieces={len(broken_piece_images)}")


if __name__ == "__main__":
    main()
