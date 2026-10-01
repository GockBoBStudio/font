"""생성 오류 판정기용 표본(G): 못 본 폰트(val 28종)의 AI 후보에서 슬롯 단위로 뽑아 사람이 라벨한다.

앱과 같은 과정(slot_split.collect: 참고 36자 → 빠진 슬롯의 후보 음절 전부 생성)을 val 폰트마다 돌리고, 후보마다 분할 모델이 역할 조각을 낸다.
슬롯 40개를 뽑는다(오래 못 채워진 초성 ㅂㄷㄸㄹㅁㅌ × ㅗㅛ·ㅘㅙㅚㅢ에 가중, 중성 6·종성 6 포함). 슬롯마다 후보 6개:
  - 중앙값 후보 1개: 후보 조각들 중 다른 후보와 가장 비슷한 것(slot_split.representative, 지금 앱의 선택)
  - 무작위 5개(중앙값 제외)
라벨: 정상 / 생성 오류 / 분할 오류 / 배치·크기 오류 / 판정 불가. 화면에는 폰트·후보 순위가 나오지 않는다.
이 표본 하나로 (1) 못 본 폰트의 생성 오류율, (2) 중앙값 선택 vs 무작위 선택의 정상 비율, (3) 판정기의 보류 평가 세트를 얻는다.
슬롯의 후보 전부는 g_all.npz에 따로 둔다(판정기 오프라인 평가용).

실행: python ml/handwriting/pq_pool_g.py [--slots 40] [--per-slot 6] [--model ml/runs/piece_quality/seg/model2]
      python ml/handwriting/pq_labeler.py g      → labeler_g.html (내려받는 파일 labels_g.json)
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
import pq_seg_eval as ev  # noqa: E402
import pq_seg_train as st  # noqa: E402
import slot_split as ss  # noqa: E402

ROOT = st.ROOT
FONTS = ROOT / "datasets/handwriting_fonts/ttf"
V1 = ROOT / "ml/runs/piece_quality/v1"
HARD_L = "ㅂㄷㄸㄹㅁㅌ"
HARD_V = ("ㅗㅛ", "ㅘㅙㅚㅢ")
MIN_PX = 20


def pick_slots(missing: list, n: int, rng: random.Random) -> list:
    def hard(s):
        return s.startswith("초성") and s.split()[1][0] in HARD_L and any(v in s for v in HARD_V)

    init, mid, fin = ([s for s in missing if s.startswith(r)] for r in ("초성", "중성", "종성"))
    hard_init = [s for s in init if hard(s)]
    rest_init = [s for s in init if not hard(s)]
    n_mid = n_fin = max(n // 7, 3)
    n_init = n - n_mid - n_fin
    n_hard = min(len(hard_init), int(n_init * 0.7))
    pick = rng.sample(hard_init, n_hard) + rng.sample(rest_init, n_init - n_hard)
    return pick + rng.sample(mid, min(n_mid, len(mid))) + rng.sample(fin, min(n_fin, len(fin)))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slots", type=int, default=40)
    ap.add_argument("--per-slot", type=int, default=6)
    ap.add_argument("--model", default=str(st.SEG / "model2"))
    ap.add_argument("--seed", type=int, default=20261003)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    model = st.UNet().to(st.DEV)
    model.load_state_dict(torch.load(Path(args.model) / "best.pt", map_location=st.DEV))
    model.eval()
    val = json.loads((ROOT / "ml/runs/aux_data/splits_effective.json").read_text())["val"]
    fonts = [f for f in val if (FONTS / f"{f.replace('/', '__')}.ttf").exists()]
    rng.shuffle(fonts)
    t0 = time.time()
    first = ss.collect(FONTS / f"{fonts[0].replace('/', '__')}.ttf")
    missing = sorted(first.missing)
    slots = pick_slots(missing, args.slots, rng)
    plan = [(fonts[i % len(fonts)], s) for i, s in enumerate(slots)]  # 슬롯마다 폰트를 돌려 가며 배정
    by_font = {}
    for f, s in plan:
        by_font.setdefault(f, []).append(s)
    items, syl, pcs = [], [], []
    all_syl, all_pc, all_meta = [], [], []
    for f, ss_list in by_font.items():
        c = first if f == fonts[0] else ss.collect(FONTS / f"{f.replace('/', '__')}.ttf")
        for s in ss_list:
            cands = []
            for ch, role, ok, piece in c.per_slot.get(s, []):
                img = np.asarray(c.images[ch])
                masks = ss.role_masks(*c.regions[ch], img)
                if masks is None:
                    continue
                rg = np.zeros((3, 128, 128), np.float32)
                for k, mk in enumerate(masks):
                    rg[k] = mk
                pred = ev.run(model, torch.from_numpy((img < 128).astype(np.float32))[None, None],
                              torch.from_numpy(rg)[None])[0, "LVT".index(role)].numpy()
                if pred.sum() >= MIN_PX:
                    cands.append({"char": ch, "role": role, "img": img, "pred": pred, "rule_clean": bool(ok)})
            if len(cands) < 2:
                print(f"건너뜀: {f} {s} 후보 {len(cands)}개")
                continue
            med = ss.representative([x["pred"] for x in cands])
            others = [i for i in range(len(cands)) if i != med]
            chosen = [med] + rng.sample(others, min(args.per_slot - 1, len(others)))
            for ci in chosen:
                x = cands[ci]
                items.append({"font": f, "char": x["char"], "role": x["role"], "slot": s, "auto_clean": x["rule_clean"],
                              "is_medoid": ci == med, "n_cands": len(cands)})
                syl.append(x["img"])
                pcs.append(x["pred"])
            for ci, x in enumerate(cands):
                all_syl.append(x["img"])
                all_pc.append(x["pred"])
                all_meta.append({"font": f, "slot": s, "char": x["char"], "role": x["role"], "cand": ci,
                                 "is_medoid": ci == med, "rule_clean": x["rule_clean"]})
        print(f"{f} ({time.time() - t0:.0f}s)", flush=True)
    order = list(range(len(items)))
    rng.shuffle(order)  # 슬롯·중앙값 순서가 화면에 드러나지 않게 섞는다
    items = [{**items[i], "id": f"g-{k:04d}", "set": "g"} for k, i in enumerate(order)]
    syl, pcs = [syl[i] for i in order], [pcs[i] for i in order]
    np.savez_compressed(V1 / "g_items.npz", syllables=np.stack(syl), pieces=np.stack(pcs))
    (V1 / "g_items.json").write_text(json.dumps({"items": items, "skipped": [], "pool": len(all_meta)},
                                                ensure_ascii=False, indent=1), encoding="utf-8")
    np.savez_compressed(V1 / "g_all.npz", syllables=np.stack(all_syl), pieces=np.stack(all_pc))
    (V1 / "g_all.json").write_text(json.dumps(all_meta, ensure_ascii=False), encoding="utf-8")
    n_med = sum(1 for it in items if it["is_medoid"])
    print(f"표본 {len(items)}개(슬롯 {len({it['slot'] for it in items})}개, 폰트 {len({it['font'] for it in items})}종, "
          f"중앙값 {n_med}개), 전체 후보 {len(all_meta)}개 → {V1 / 'g_items.json'}")


if __name__ == "__main__":
    main()
