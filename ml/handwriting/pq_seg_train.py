"""분할 학습: 음절 이미지 + 구역 사전 정보(3장) → 역할별 픽셀 마스크 3장(다중 라벨).

입력 4채널(잉크, L·V·T 구역), 출력 3채널 로짓. 손실은 BCE + Dice.
AI 출력처럼 보이게 학습 중에 흐림·획 굵기 변형·약한 탄성 왜곡·회색 가장자리를 넣는다(입력·정답·구역에 같은 변형).
체크포인트는 검증 폰트(제작자가 다른 폰트)의 「잉크 위 픽셀 IoU」로 고른다.

실행: python ml/handwriting/pq_seg_train.py [에폭=8] [출력 폴더=ml/runs/piece_quality/seg/model]
"""
import os
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parents[2]
# 데이터 폴더(data_{train,val,test}.npz). 학습 폰트를 바꾼 실험은 SEG_DIR로 다른 폴더를 가리킨다.
SEG = Path(os.environ.get("SEG_DIR", ROOT / "ml/runs/piece_quality/seg"))
IN_REGION_MIN = 0.85
DEV = torch.device("mps" if torch.backends.mps.is_available() else "cpu")


def load(name: str):
    z = np.load(SEG / f"data_{name}.npz")
    n = len(z["full"])
    ink = torch.from_numpy((z["full"] < 128).astype(np.float32))[:, None]
    reg = torch.from_numpy(np.unpackbits(z["reg"], axis=1)[:, :3 * 128 * 128].reshape(n, 3, 128, 128).astype(np.float32))
    gt = torch.from_numpy(np.unpackbits(z["gt"], axis=1)[:, :3 * 128 * 128].reshape(n, 3, 128, 128).astype(np.float32))
    final, font = z["final"], z["font"]
    # 폰트마다 부품 나눔 관례가 다르다(겹모음의 ㅗ를 초성 부품에 넣는 폰트 등). (폰트, 중성) 조합 단위로
    # 정답이 구역 안에 든 비율이 낮으면 정답이 의미와 다르다고 보고 뺀다. 글자 단위로 거르면 붙은 글자가 빠진다.
    jung = np.array([(ord(c) - 0xAC00) // 28 % 21 for c in z["char"]])
    inside = ((gt * reg).sum((2, 3)) / gt.sum((2, 3)).clamp(min=1)).numpy()
    keep = np.ones(n, bool)
    for f in set(font):
        for j in set(jung[font == f]):
            s = (font == f) & (jung == j)
            if inside[s][:, :2].mean(0).min() < IN_REGION_MIN:
                keep[s] = False
    keep &= font != "noonnu/1765"  # 글자가 프레임에서 아주 작게 그려지는 정규화 문제(AI 출력과 다름)
    print(f"{name}: {n}장 중 {int((~keep).sum())}장 제외", flush=True)
    k = torch.from_numpy(keep)
    return ink[k], reg[k], gt[k], final[keep], font[keep]


def block(i, o):
    return nn.Sequential(nn.Conv2d(i, o, 3, padding=1), nn.BatchNorm2d(o), nn.ReLU(), nn.Conv2d(o, o, 3, padding=1),
                         nn.BatchNorm2d(o), nn.ReLU())


class UNet(nn.Module):
    def __init__(self, c=(16, 32, 64, 128)):
        super().__init__()
        self.enc = nn.ModuleList([block(4, c[0]), block(c[0], c[1]), block(c[1], c[2]), block(c[2], c[3])])
        self.dec = nn.ModuleList([block(c[3] + c[2], c[2]), block(c[2] + c[1], c[1]), block(c[1] + c[0], c[0])])
        self.head = nn.Conv2d(c[0], 3, 1)

    def forward(self, x):
        skips = []
        for i, e in enumerate(self.enc):
            x = e(x if i == 0 else F.max_pool2d(x, 2))
            skips.append(x)
        x = skips.pop()
        for d in self.dec:
            x = d(torch.cat([F.interpolate(x, scale_factor=2, mode="bilinear", align_corners=False), skips.pop()], 1))
        return self.head(x)


def augment(ink, reg, gt):
    """배치 전체에 같은 종류의 변형을 (장마다 무작위로) 적용한다. 입력 잉크는 회색 가장자리를 가진 실수값이 된다."""
    b = ink.shape[0]
    x = torch.cat([ink, reg, gt], 1)  # 7채널을 함께 변형
    # 약한 탄성 왜곡
    theta = torch.eye(2, 3, device=x.device).repeat(b, 1, 1)
    theta[:, :, :2] += 0.04 * torch.randn(b, 2, 2, device=x.device)
    theta[:, :, 2] += 0.03 * torch.randn(b, 2, device=x.device)
    grid = F.affine_grid(theta, x.shape, align_corners=False)
    noise = F.interpolate(0.012 * torch.randn(b, 2, 6, 6, device=x.device), size=x.shape[-2:], mode="bicubic",
                          align_corners=False).permute(0, 2, 3, 1)
    x = F.grid_sample(x, grid + noise, mode="bilinear", padding_mode="zeros", align_corners=False)
    # 획 굵기 변형: 절반은 살짝 굵게, 4분의 1은 살짝 가늘게(잉크와 정답에 같이)
    r = torch.rand(b, 1, 1, 1, device=x.device)
    ink_g, rest = x[:, :1], x[:, 1:]
    fat = F.max_pool2d(torch.cat([ink_g, rest[:, 3:]], 1), 3, 1, 1)
    thin = -F.max_pool2d(-torch.cat([ink_g, rest[:, 3:]], 1), 3, 1, 1)
    mixed = torch.where(r < 0.5, fat, torch.where(r < 0.75, thin, torch.cat([ink_g, rest[:, 3:]], 1)))
    ink_g, gt_g = mixed[:, :1], mixed[:, 1:]
    # 구역 사전 정보를 흔든다: 폰트·AI마다 자모 위치가 구역 표와 다르므로, 구역을 그대로 믿지 않게 한다
    th = torch.eye(2, 3, device=x.device).repeat(b, 1, 1)
    scale = 1 + 0.15 * (2 * torch.rand(b, 2, device=x.device) - 1)
    th[:, 0, 0], th[:, 1, 1] = scale[:, 0], scale[:, 1]
    th[:, :, 2] = 0.16 * (2 * torch.rand(b, 2, device=x.device) - 1)
    rest = torch.cat([F.grid_sample(rest[:, :3], F.affine_grid(th, rest[:, :3].shape, align_corners=False),
                                    mode="bilinear", padding_mode="zeros", align_corners=False), rest[:, 3:]], 1)
    rest[:, :3] = rest[:, :3] * (torch.rand(b, 1, 1, 1, device=x.device) > 0.15).float()
    # 흐림 + 회색 가장자리
    k = torch.tensor([1., 2., 1.], device=x.device)
    k = (k[:, None] * k[None]) / 16
    blurred = F.conv2d(F.pad(ink_g, (1, 1, 1, 1), mode="replicate"), k[None, None])
    ink_g = torch.where(torch.rand(b, 1, 1, 1, device=x.device) < 0.6, blurred, ink_g)
    return ink_g, (rest[:, :3] > 0.5).float(), (gt_g > 0.5).float() * (ink_g > 0.2).float()


def losses(logit, gt, has_role):
    p = torch.sigmoid(logit)
    bce = F.binary_cross_entropy_with_logits(logit, gt, reduction="none").mean((2, 3))
    inter = (p * gt).sum((2, 3))
    dice = 1 - (2 * inter + 1) / (p.sum((2, 3)) + gt.sum((2, 3)) + 1)
    return ((bce + dice) * has_role).sum() / has_role.sum().clamp(min=1)


@torch.no_grad()
def evaluate(model, data):
    ink, reg, gt, final, _ = data
    model.eval()
    inter, union = np.zeros(3), np.zeros(3)
    for i in range(0, len(ink), 128):
        x = torch.cat([ink[i:i + 128], reg[i:i + 128]], 1).to(DEV)
        pred = (torch.sigmoid(model(x)) > 0.5) & (ink[i:i + 128].to(DEV) > 0.5)
        g = (gt[i:i + 128].to(DEV) > 0.5) & (ink[i:i + 128].to(DEV) > 0.5)
        fin = torch.from_numpy(final[i:i + 128]).to(DEV)
        for k in range(3):
            use = torch.ones_like(fin) if k < 2 else fin
            inter[k] += ((pred[:, k] & g[:, k]).sum((1, 2)) * use).sum().item()
            union[k] += ((pred[:, k] | g[:, k]).sum((1, 2)) * use).sum().item()
    return inter / np.maximum(union, 1)


def main() -> None:
    epochs = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else SEG / "model"
    out.mkdir(parents=True, exist_ok=True)
    tr, va = load("train"), load("val")
    print(f"학습 {len(tr[0])}장 검증 {len(va[0])}장 장치 {DEV}", flush=True)
    model = UNet().to(DEV)
    opt = torch.optim.AdamW(model.parameters(), 2e-3, weight_decay=1e-4)
    steps = epochs * (len(tr[0]) // 32)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, 2e-3, total_steps=steps)
    best, t0 = -1.0, time.time()
    for ep in range(epochs):
        model.train()
        perm = torch.randperm(len(tr[0]))
        tot = 0.0
        for i in range(0, len(perm) - 31, 32):
            idx = perm[i:i + 32]
            ink, reg, gt = (t[idx].to(DEV) for t in tr[:3])
            has_role = torch.ones(len(idx), 3, device=DEV)
            has_role[:, 2] = torch.from_numpy(tr[3][idx.numpy()]).float().to(DEV)
            ink, reg, gt = augment(ink, reg, gt)
            loss = losses(model(torch.cat([ink, reg], 1)), gt, has_role)
            opt.zero_grad()
            loss.backward()
            opt.step()
            sched.step()
            tot += loss.item()
        iou = evaluate(model, va)
        print(f"에폭 {ep + 1}/{epochs} 손실 {tot / (len(perm) // 32):.3f} 검증 IoU L {iou[0]:.3f} V {iou[1]:.3f} "
              f"T {iou[2]:.3f} 평균 {iou.mean():.3f} ({time.time() - t0:.0f}s)", flush=True)
        if iou.mean() > best:
            best = iou.mean()
            torch.save(model.state_dict(), out / "best.pt")
    print(f"완료: 최고 검증 IoU {best:.3f}")


if __name__ == "__main__":
    main()
