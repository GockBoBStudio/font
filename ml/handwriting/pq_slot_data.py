"""1단계: 사용자 폰트와 못 본 폰트(val 28종)에서 앱과 같은 후보 생성 + 분할 모델 조각을 한 번 만들어 저장한다.

이후 분석(일치도 변형, k=10/5 시뮬레이션, 중앙값 선택, 라벨 표본, 판정)은 전부 이 저장물에서 나온다. 다시 생성하지 않는다.

폰트마다 slot_data/<폰트>.npz:
  chars(N)            후보 음절(중복 없음)         syl(N,128,128) uint8  AI 음절 이미지
  pred(N,3,2048) u8   분할 모델 조각 L·V·T(packbits, 후보에 해당하는 역할만 쓴다)
  cand_syl(M) cand_role(M) cand_slot(M) cand_rule(M)   후보: 음절 번호, 역할(0/1/2), 슬롯 번호, 규칙 깔끔 여부
slot_data/<폰트>.json: {"slots": [...], "structural": {슬롯: 11,172자 중 이 슬롯을 갖는 음절 수(참고 제외)}}
이어서 하기: 이미 있는 폰트는 건너뛴다.

실행: python ml/handwriting/pq_slot_data.py [--model ml/runs/piece_quality/seg/model2]
"""
import argparse
import json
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
OUT = ROOT / "ml/runs/piece_quality/slot_data"


def one_font(ttf: Path, model) -> tuple:
    c = ss.collect(ttf)
    slots = sorted(c.missing)
    sidx = {s: i for i, s in enumerate(slots)}
    chars = sorted({ch for s in slots for ch, *_ in c.per_slot.get(s, [])})
    cidx = {ch: i for i, ch in enumerate(chars)}
    imgs, ink, reg, keep = [], [], [], []
    for ch in chars:
        img = np.asarray(c.images[ch])
        masks = ss.role_masks(*c.regions[ch], img)
        if masks is None:
            keep.append(False)
            imgs.append(img)
            ink.append(np.zeros((128, 128), np.float32))
            reg.append(np.zeros((3, 128, 128), np.float32))
            continue
        rg = np.zeros((3, 128, 128), np.float32)
        for k, mk in enumerate(masks):
            rg[k] = mk
        keep.append(True)
        imgs.append(img)
        ink.append((img < 128).astype(np.float32))
        reg.append(rg)
    pred = ev.run(model, torch.from_numpy(np.stack(ink))[:, None], torch.from_numpy(np.stack(reg))).numpy()  # (N,3,H,W)
    packed = np.stack([[np.packbits(pred[i, r]) for r in range(3)] for i in range(len(chars))])
    cand = [(cidx[ch], "LVT".index(role), sidx[s], bool(ok)) for s in slots for ch, role, ok, _ in c.per_slot.get(s, [])
            if keep[cidx[ch]]]
    refs = set(c.refs)
    slot_tab = ss.slot_table()
    structural = {s: 0 for s in slots}
    for ch, d in slot_tab.items():
        if ch in refs:
            continue
        for s in d.values():
            if s in structural:
                structural[s] += 1
    arrs = {"chars": np.array(chars), "syl": np.stack(imgs).astype(np.uint8), "pred": packed.astype(np.uint8),
            "cand_syl": np.array([x[0] for x in cand], np.int32), "cand_role": np.array([x[1] for x in cand], np.int8),
            "cand_slot": np.array([x[2] for x in cand], np.int32), "cand_rule": np.array([x[3] for x in cand], bool)}
    return arrs, {"slots": slots, "structural": structural}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=str(st.SEG / "model2"))
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    model = st.UNet().to(st.DEV)
    model.load_state_dict(torch.load(Path(args.model) / "best.pt", map_location=st.DEV))
    model.eval()
    val = json.loads((ROOT / "ml/runs/aux_data/splits_effective.json").read_text())["val"]
    targets = [("user/ai36", ROOT / "target/handwriting/ai36.ttf")] + \
              [(f, FONTS / f"{f.replace('/', '__')}.ttf") for f in val if (FONTS / f"{f.replace('/', '__')}.ttf").exists()]
    t0 = time.time()
    for n, (name, path) in enumerate(targets, 1):
        stem = name.replace("/", "__")
        if (OUT / f"{stem}.json").exists():
            continue
        try:
            arrs, meta = one_font(path, model)
        except Exception as e:  # 폰트별로 기록하고 계속한다
            print(f"[{n}/{len(targets)}] {name} 실패: {e!r}", flush=True)
            continue
        np.savez_compressed(OUT / f"{stem}.npz", **arrs)
        (OUT / f"{stem}.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")  # 마지막에 써서 완료 표시
        print(f"[{n}/{len(targets)}] {name}: 음절 {len(arrs['chars'])}개 후보 {len(arrs['cand_syl'])}개 ({time.time() - t0:.0f}s)", flush=True)
    done = sum(1 for p in OUT.glob("*.json"))
    print(f"완료: 폰트 {done}/{len(targets)}개 → {OUT}")


if __name__ == "__main__":
    main()
