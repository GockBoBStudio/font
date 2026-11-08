"""분할 모델 평가.

1. 시험 폰트: 구역 표만으로 픽셀을 나눈 기준선 vs 모델의 잉크 위 픽셀 IoU (깨끗한 입력 / 흐림·굵기 변형을 준 입력)
2. AI 음절(V1 표본 s_items): 정답이 없으므로 (음절 | 초 | 중 | 종) 그림으로 눈으로 본다. 모델 마스크는 잉크와 겹친 부분만 색칠한다.

실행: python ml/handwriting/pq_seg_eval.py [모델 폴더=ml/runs/piece_quality/seg/model] [그림 수=24]
"""
import random
import sys
from pathlib import Path

import numpy as np
import torch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_seg_train as st  # noqa: E402
import slot_split as ss  # noqa: E402

ROOT = st.ROOT


def run(model, ink, reg):
    out = []
    with torch.no_grad():
        for i in range(0, len(ink), 128):
            x = torch.cat([ink[i:i + 128], reg[i:i + 128]], 1).to(st.DEV)
            out.append((torch.sigmoid(model(x)) > 0.5).cpu() & (ink[i:i + 128] > 0.5))
    return torch.cat(out)


def iou(pred, gt, ink, final):
    g = (gt > 0.5) & (ink > 0.5)
    res = []
    for k in range(3):
        use = torch.ones(len(pred), dtype=torch.bool) if k < 2 else torch.from_numpy(final)
        i = ((pred[:, k] & g[:, k]).sum((1, 2)) * use).sum().item()
        u = ((pred[:, k] | g[:, k]).sum((1, 2)) * use).sum().item()
        res.append(i / max(u, 1))
    return res


def main() -> None:
    mdir = Path(sys.argv[1]) if len(sys.argv) > 1 else st.SEG / "model"
    n_fig = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    model = st.UNet().to(st.DEV)
    model.load_state_dict(torch.load(mdir / "best.pt", map_location=st.DEV))
    model.eval()

    ink, reg, gt, final, font = st.load("test")
    print(f"시험 {len(ink)}장", flush=True)
    base = (reg > 0.5) & (ink > 0.5)
    print("기준선(구역만)  ", " ".join(f"{v:.3f}" for v in iou(base, gt, ink, final)))
    print("모델(깨끗한 입력)", " ".join(f"{v:.3f}" for v in iou(run(model, ink, reg), gt, ink, final)))
    torch.manual_seed(0)
    a_ink, a_reg, a_gt = st.augment(ink.to(st.DEV), reg.to(st.DEV), gt.to(st.DEV))
    a_ink, a_reg, a_gt = a_ink.cpu(), a_reg.cpu(), a_gt.cpu()
    a_gt = (a_gt > 0.5).float()
    print("기준선(변형 입력)", " ".join(f"{v:.3f}" for v in iou((a_reg > 0.5) & (a_ink > 0.5), a_gt, a_ink, final)))
    print("모델(변형 입력)  ", " ".join(f"{v:.3f}" for v in iou(run(model, a_ink, a_reg), a_gt, a_ink, final)))
    # 덩어리 정답을 못 만드는 글자(한 덩어리가 두 역할에 걸침) = 자모가 붙은 글자. 덩어리 정답 폰트로는 배우지 못하는 경우다.
    from pq_seg_contour import contour_roles
    touch = np.array([contour_roles((ink[i, 0].numpy() < 0.5).astype(np.uint8) * 255, list(reg[i].numpy() > 0.5),
                                    3 if final[i] else 2) is None for i in range(len(ink))])
    pred = run(model, ink, reg)
    for name, s in (("붙은 글자", touch), ("떨어진 글자", ~touch)):
        t = torch.from_numpy(s)
        print(f"  {name} {int(s.sum())}장", " ".join(f"{v:.3f}" for v in iou(pred[t], gt[t], ink[t], final[s])),
              "| 기준선", " ".join(f"{v:.3f}" for v in iou(base[t], gt[t], ink[t], final[s])))
    for f in sorted(set(font)):
        s = font == f
        print(f"  {f:28s}", " ".join(f"{v:.3f}" for v in iou(run(model, ink[s], reg[s]), gt[s], ink[s], final[s])),
              "| 기준선", " ".join(f"{v:.3f}" for v in iou(base[s], gt[s], ink[s], final[s])))

    # AI 음절 그림
    import json
    meta = json.loads((ROOT / "ml/runs/piece_quality/v1/s_items.json").read_text(encoding="utf-8"))["items"]
    z = np.load(ROOT / "ml/runs/piece_quality/v1/s_items.npz")
    idx = list(range(len(meta)))
    random.Random(3).shuffle(idx)
    rows = []
    for i in idx:
        ch, img = meta[i]["char"], z["syllables"][i]
        r = ss.noto_regions([ch])
        if ch not in r:
            continue
        masks = ss.role_masks(*r[ch], img)
        if masks is None:
            continue
        rg = np.zeros((3, 128, 128), np.float32)
        for k, m in enumerate(masks):
            rg[k] = m
        ink_t = torch.from_numpy((img < 128).astype(np.float32))[None, None]
        pred = run(model, ink_t, torch.from_numpy(rg)[None])[0].numpy()
        tiles = [img]
        for k in range(3):
            rgb = np.stack([img] * 3, -1)
            rgb[img < 128] = (190, 190, 190)
            rgb[pred[k]] = ((220, 0, 0), (0, 90, 220), (0, 150, 0))[k]
            tiles.append(rgb)
        rows.append(np.concatenate([np.stack([tiles[0]] * 3, -1)] + tiles[1:], 1))
        if len(rows) >= n_fig:
            break
    cols = 2
    rows = [np.concatenate(rows[j:j + cols], 1) for j in range(0, len(rows) - cols + 1, cols)]
    Image.fromarray(np.concatenate(rows, 0)).save(mdir / "ai_sheet.png")
    print("→", mdir / "ai_sheet.png")


if __name__ == "__main__":
    main()
