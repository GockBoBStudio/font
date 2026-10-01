"""분할 모델 조각으로 빠진 슬롯을 얼마나 채울 수 있나(pq_cover.py와 같은 폰트·같은 후보로 규칙과 나란히 잰다).

폰트마다 앱과 같은 과정(slot_split.collect: 참고 36자 → 빠진 슬롯의 후보 음절 전부 생성)을 돌리고, 후보마다 모델이 역할 조각을 낸다.
모델에는 「깔끔함」 판정이 없다. 지금까지 사람 라벨이 전부 정상이라 불량 예시가 없어 판정 기준을 검증할 수 없기 때문이다.
그래서 세 가지를 따로 잰다.
  1. 모델 조각이 (너무 작지 않게) 나온 슬롯 비율. 생성 오류는 거르지 않은 상한이다.
  2. 규칙(역할별)이 깔끔하다고 한 후보에서 모델 조각과 규칙 조각의 IoU. 모델이 깔끔한 조각을 망치는지 본다.
  3. 규칙이 깔끔하다고 하지 않은 후보에서 모델이 새로 내는 조각 수.

실행: python ml/handwriting/pq_cover_model.py [--fonts 10] [--user] [--model ml/runs/piece_quality/seg/model2]
결과: ml/runs/piece_quality/cover/cover_model.json
"""
import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_cover as pc  # noqa: E402  (slot_table·noto_regions 캐시를 씌운다)
import pq_seg_eval as ev  # noqa: E402
import pq_seg_train as st  # noqa: E402
import slot_split as ss  # noqa: E402

MIN_MODEL_PX = 20  # 이보다 작은 모델 조각은 빈 조각으로 본다


def measure(ttf: Path, model) -> dict:
    c = ss.collect(ttf)
    missing = sorted(c.missing)
    flags = pc.flags_for(c, missing, "role")
    cand = []  # (슬롯 순번, 후보 순번)
    inks, regs = [], []
    for si, s in enumerate(missing):
        for ci, (ch, role, ok, piece) in enumerate(c.per_slot.get(s, [])):
            img = np.asarray(c.images[ch])
            masks = ss.role_masks(*c.regions[ch], img)
            if masks is None:
                continue
            rg = np.zeros((3, 128, 128), np.float32)
            for k, mk in enumerate(masks):
                rg[k] = mk
            inks.append((img < 128).astype(np.float32))
            regs.append(rg)
            cand.append((si, ci))
    pred = ev.run(model, torch.from_numpy(np.stack(inks))[:, None], torch.from_numpy(np.stack(regs)))
    got = [False] * len(missing)
    rule_got = [bool(any(flags[s])) for s in missing]
    iou_clean, new_pieces, n_unclean = [], 0, 0
    for (si, ci), p in zip(cand, pred):
        s = missing[si]
        ch, role, ok, piece = c.per_slot[s][ci]
        mp = p["LVT".index(role)].numpy()
        if mp.sum() >= MIN_MODEL_PX:
            got[si] = True
        if flags[s][ci]:
            iou_clean.append((mp & piece).sum() / max((mp | piece).sum(), 1))
        else:
            n_unclean += 1
            new_pieces += int(mp.sum() >= MIN_MODEL_PX)
    by_role = {}
    for role in ("초성", "중성", "종성"):
        idx = [i for i, s in enumerate(missing) if s.startswith(role)]
        by_role[role] = [len(idx), sum(got[i] for i in idx), sum(rule_got[i] for i in idx)]
    return {"missing": len(missing), "model_filled": sum(got), "rule_filled": sum(rule_got),
            "iou_clean_mean": float(np.mean(iou_clean)), "iou_clean_ge09": float(np.mean(np.array(iou_clean) >= 0.9)),
            "iou_clean_n": len(iou_clean), "unclean_cands": n_unclean, "unclean_model_pieces": new_pieces,
            "by_role": by_role, "model_unfilled": [s for s, g in zip(missing, got) if not g]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts", type=int, default=10)
    ap.add_argument("--user", action="store_true")
    ap.add_argument("--model", default=str(st.SEG / "model2"))
    args = ap.parse_args()
    model = st.UNet().to(st.DEV)
    model.load_state_dict(torch.load(Path(args.model) / "best.pt", map_location=st.DEV))
    model.eval()
    rng = random.Random(0)
    val = json.loads((pc.ROOT / "ml/runs/aux_data/splits_effective.json").read_text())["val"]
    targets = [(f, pc.FONTS / f"{f.replace('/', '__')}.ttf") for f in rng.sample(val, min(args.fonts, len(val)))]
    if args.user:
        targets.insert(0, ("user/ai36", pc.ROOT / "target/handwriting/ai36.ttf"))
    res, t0 = {}, time.time()
    for n, (name, path) in enumerate(targets, 1):
        try:
            r = res[name] = measure(path, model)
            print(f"[{n}/{len(targets)}] {name}: 빠진 {r['missing']} 중 규칙 {r['rule_filled']} 모델 {r['model_filled']}, "
                  f"규칙 깔끔 후보에서 IoU {r['iou_clean_mean']:.3f} ({time.time() - t0:.0f}s)", flush=True)
        except Exception as e:  # 폰트별로 기록하고 계속한다
            res[name] = {"error": repr(e)}
            print(f"[{n}/{len(targets)}] {name} 실패: {e!r}", flush=True)
        (pc.OUT / "cover_model.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = [r for r in res.values() if "error" not in r]
    print(f"\n== 요약 {len(ok)}개 폰트, 실패 {len(res) - len(ok)}개 ==")
    print(f"빠진 슬롯 평균 {np.mean([r['missing'] for r in ok]):.0f}개: 규칙(역할별)이 채움 "
          f"{np.mean([r['rule_filled'] / r['missing'] for r in ok]):.1%}, 모델 조각이 나옴 "
          f"{np.mean([r['model_filled'] / r['missing'] for r in ok]):.1%} (최소 {min(r['model_filled'] / r['missing'] for r in ok):.1%})")
    for role in ("초성", "중성", "종성"):
        tot = sum(r["by_role"][role][0] for r in ok)
        print(f"  {role}: 전체 {tot}, 규칙 {sum(r['by_role'][role][2] for r in ok)}, 모델 {sum(r['by_role'][role][1] for r in ok)}")
    print(f"규칙이 깔끔하다고 한 후보 {sum(r['iou_clean_n'] for r in ok)}개: 모델과 규칙 조각 IoU 평균 "
          f"{np.mean([r['iou_clean_mean'] for r in ok]):.3f}, 0.9 이상 {np.mean([r['iou_clean_ge09'] for r in ok]):.1%}")
    print(f"규칙이 깔끔하다고 하지 않은 후보 {sum(r['unclean_cands'] for r in ok)}개 중 모델이 조각을 낸 것 "
          f"{sum(r['unclean_model_pieces'] for r in ok)}개")


if __name__ == "__main__":
    main()
