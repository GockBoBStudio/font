"""모든 빠진 슬롯의 일치도(후보 조각끼리 IoU 평균)를 못 본 폰트 전체와 사용자 폰트에서 라벨 없이 잰다.

폰트마다 앱과 같은 과정(slot_split.collect)으로 후보를 만들고 분할 모델 조각을 낸 뒤, pq_consensus.py와 같은 방식으로
슬롯 점수를 계산한다. 폰트별로 parts/*.json에 저장해 끊겨도 이어서 할 수 있다(이미 있는 폰트는 건너뜀).
점수가 낮은 슬롯(기본 0.45 미만)의 후보 이미지·조각은 low_<폰트>.npz에 따로 두어 라벨 표본(H)을 만드는 데 쓴다.

실행: python ml/handwriting/pq_slot_scores.py [--model ml/runs/piece_quality/seg/model2] [--low 0.45]
결과: ml/runs/piece_quality/slot_scores/{parts,summary.json}
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_consensus as pcs  # noqa: E402
import pq_seg_eval as ev  # noqa: E402
import pq_seg_train as st  # noqa: E402
import slot_split as ss  # noqa: E402

ROOT = st.ROOT
FONTS = ROOT / "datasets/handwriting_fonts/ttf"
OUT = ROOT / "ml/runs/piece_quality/slot_scores"
MIN_PX = 20


def score_font(ttf: Path, model, low: float):
    c = ss.collect(ttf)
    scores, low_imgs, low_pcs, low_meta = {}, [], [], []
    for s in sorted(c.missing):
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
                cands.append((ch, role, img, pred))
        if len(cands) < 2:
            scores[s] = {"score": None, "n": len(cands)}
            continue
        ns = [pcs.norm(x[3]) for x in cands]
        per = [float(np.mean([(a & b).sum() / max((a | b).sum(), 1) for b in ns if b is not a])) for a in ns]
        scores[s] = {"score": float(np.mean(per)), "n": len(cands)}
        if scores[s]["score"] < low:
            for (ch, role, img, pred), p in zip(cands, per):
                low_imgs.append(img)
                low_pcs.append(pred)
                low_meta.append({"slot": s, "char": ch, "role": role, "cand_score": p})
    return scores, low_imgs, low_pcs, low_meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=str(st.SEG / "model2"))
    ap.add_argument("--low", type=float, default=0.45)
    args = ap.parse_args()
    (OUT / "parts").mkdir(parents=True, exist_ok=True)
    model = st.UNet().to(st.DEV)
    model.load_state_dict(torch.load(Path(args.model) / "best.pt", map_location=st.DEV))
    model.eval()
    val = json.loads((ROOT / "ml/runs/aux_data/splits_effective.json").read_text())["val"]
    targets = [("user/ai36", ROOT / "target/handwriting/ai36.ttf")] + \
              [(f, FONTS / f"{f.replace('/', '__')}.ttf") for f in val if (FONTS / f"{f.replace('/', '__')}.ttf").exists()]
    t0 = time.time()
    for n, (name, path) in enumerate(targets, 1):
        part = OUT / "parts" / f"{name.replace('/', '__')}.json"
        if part.exists():
            continue
        try:
            scores, imgs, pcs_, meta = score_font(path, model, args.low)
        except Exception as e:  # 폰트별로 기록하고 계속한다
            print(f"[{n}/{len(targets)}] {name} 실패: {e!r}", flush=True)
            continue
        if imgs:
            np.savez_compressed(OUT / "parts" / f"low_{name.replace('/', '__')}.npz", syllables=np.stack(imgs), pieces=np.stack(pcs_))
        part.write_text(json.dumps({"font": name, "scores": scores, "low_meta": meta}, ensure_ascii=False), encoding="utf-8")
        v = [x["score"] for x in scores.values() if x["score"] is not None]
        print(f"[{n}/{len(targets)}] {name}: 슬롯 {len(v)}개 점수 중앙 {np.median(v):.2f} 최소 {min(v):.2f} "
              f"{args.low} 미만 {sum(x < args.low for x in v)}개 ({time.time() - t0:.0f}s)", flush=True)
    summ = {}
    for p in sorted((OUT / "parts").glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        summ[d["font"]] = d["scores"]
    (OUT / "summary.json").write_text(json.dumps(summ, ensure_ascii=False), encoding="utf-8")
    print(f"완료: 폰트 {len(summ)}개 → {OUT / 'summary.json'}")


if __name__ == "__main__":
    main()
