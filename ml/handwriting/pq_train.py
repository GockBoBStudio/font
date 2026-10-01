"""P2 첫 실험: 조각 자모 분류기 하나만 학습해 「AI가 목표 자모를 잘못 그린 조각(생성 오류)」을 가르는지 본다.

왜 이 실험이 먼저인가: 사람 라벨에서 규칙(자동 깔끔)이 통과시킨 조각의 불량 155개 중 분할 오류는 0개, 전부 생성 오류였다.
마스크를 고쳐 만든 나쁜 조각은 분할 오류만 가르치므로 이미 규칙이 잡는 것을 가르친다. 생성 오류를 잡을 수 있는 것은
「이 조각이 목표 자모인가」를 답하는 분류 출력뿐이다. 이것이 AI가 잘못 그린 자모를 가르지 못하면 이 계획은 지금의
10% 불량률을 못 넘는다.

입력: 음절(회색 128×128) + 조각 마스크(0/1) + 역할 원핫(3). 출력: 자모 68종 중 그 역할의 자모(초 19 / 중 21 / 종 28).
학습: 실제 폰트 D1의 자동 깔끔 조각(분할이 맞으므로 정답 자모가 정확하다). 검증: 폰트 단위 분리(val 폰트).
평가: V1·V2 중 규칙이 통과시킨 조각에서 정상 대 생성 오류 AUC(P(목표 자모) 점수). 사람 라벨은 학습에 쓰지 않는다.

실행: python ml/handwriting/pq_train.py [--steps 6000] [--out DIR]
"""
import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))


def decompose(ch: str) -> tuple[int, int, int]:
    """음절 → (초성, 중성, 종성) 번호. 종성 0 = 받침 없음. slot_split.decompose와 같은 값이다."""
    code = ord(ch) - 0xAC00
    return code // 588, code % 588 // 28, code % 28


AUX = ROOT / "ml/runs/aux_data"
TRAIN = ROOT / "ml/runs/piece_quality/train"
V1 = ROOT / "ml/runs/piece_quality/v1"
N = [19, 21, 28]  # 초·중·종 자모 수
OFFSET = [0, 19, 40]
DEV = "mps" if torch.backends.mps.is_available() else "cpu"


class PieceNet(nn.Module):
    """작은 합성곱: (음절, 마스크) 2채널 → 역할별 자모 로짓. 역할은 머리를 고르는 데 쓴다."""

    def __init__(self, width: int = 32):
        super().__init__()
        ch = [2, width, width * 2, width * 4, width * 4]
        layers = []
        for a, b in zip(ch, ch[1:]):
            layers += [nn.Conv2d(a, b, 3, stride=2, padding=1), nn.BatchNorm2d(b), nn.ReLU(inplace=True)]
        self.body = nn.Sequential(*layers)
        self.heads = nn.ModuleList([nn.Linear(ch[-1], n) for n in N])

    def forward(self, x: torch.Tensor, role: torch.Tensor) -> torch.Tensor:
        f = self.body(x).mean((2, 3))
        # 역할 밖 자리는 아주 작은 값으로 채워, 소프트맥스가 그 역할의 자모 범위 안에서만 일어나게 한다.
        out = torch.full((len(x), max(N)), -1e4, device=x.device)
        for r in range(3):
            sel = role == r
            if sel.any():
                out[sel, : N[r]] = self.heads[r](f[sel])
        return out


def load_train(val_frac: float = 0.06, seed: int = 0):
    labels = json.loads((AUX / "d1_labels.json").read_text(encoding="utf-8"))
    images = np.load(AUX / "d1_images.npz")["images"]
    p = np.load(TRAIN / "pieces.npz")
    fonts = json.loads((TRAIN / "d1_fonts.json").read_text())
    keep = np.where(p["clean"])[0]  # 자동 깔끔만: 분할이 맞아 정답 자모가 정확하다
    uniq = sorted(set(fonts))
    rng = random.Random(seed)
    val_fonts = set(rng.sample(uniq, max(1, int(len(uniq) * val_frac))))
    is_val = np.array([fonts[s] in val_fonts for s in p["src"][keep]])
    return images, p, keep[~is_val], keep[is_val], len(val_fonts)


def batch(images, p, idx, augment: bool, rng: np.random.Generator):
    syl = images[p["src"][idx]].astype(np.float32) / 127.5 - 1
    piece = np.unpackbits(p["bits"][idx], axis=1)[:, :128 * 128].reshape(-1, 128, 128).astype(np.float32)
    if augment:  # 굵기·위치 변화를 조금 흉내 낸다(같은 이동을 음절과 마스크에 함께 적용)
        for k in range(len(idx)):
            dy, dx = rng.integers(-4, 5, 2)
            syl[k] = np.roll(syl[k], (dy, dx), (0, 1))
            piece[k] = np.roll(piece[k], (dy, dx), (0, 1))
    x = torch.from_numpy(np.stack([syl, piece], 1)).to(DEV)
    return x, torch.from_numpy(p["role"][idx].astype(np.int64)).to(DEV), torch.from_numpy(p["jamo"][idx].astype(np.int64)).to(DEV)


@torch.no_grad()
def accuracy(model, images, p, idx, n=6000):
    model.eval()
    idx = idx[:n]
    hit = np.zeros(3)
    cnt = np.zeros(3)
    for s in range(0, len(idx), 256):
        i = idx[s:s + 256]
        x, role, jamo = batch(images, p, i, False, np.random.default_rng(0))
        pred = model(x, role).argmax(1)
        for r in range(3):
            m = role == r
            hit[r] += (pred[m] == jamo[m]).sum().item()
            cnt[r] += m.sum().item()
    return hit / np.maximum(cnt, 1)


@torch.no_grad()
def score_v(model) -> dict:
    """V1·V2의 P(목표 자모 | 음절, 조각, 역할). 사람 라벨은 여기서 쓰지 않는다."""
    model.eval()
    out = {}
    for which in ("v1", "v2"):
        meta = json.loads((V1 / f"{which}_items.json").read_text(encoding="utf-8"))["items"]
        z = np.load(V1 / f"{which}_items.npz")
        for k, it in enumerate(meta):
            syl = z["syllables"][k].astype(np.float32) / 127.5 - 1
            x = torch.from_numpy(np.stack([syl, z["pieces"][k].astype(np.float32)])[None]).to(DEV)
            role = torch.tensor(["LVT".index(it["role"])], device=DEV)
            l, v, t = decompose(it["char"])
            target = [l, v, t]["LVT".index(it["role"])]
            prob = F.softmax(model(x, role)[0], -1)[target].item()
            out[it["id"]] = prob
    return out


def auc(score, bad):
    p, n = score[bad], score[~bad]
    return float((p[:, None] < n[None, :]).mean() + 0.5 * (p[:, None] == n[None, :]).mean())


def eval_gen(scores: dict) -> str:
    """규칙 통과 조각에서 정상 대 생성 오류 AUC. 이것이 이 실험의 핵심 지표다."""
    lab = {i["id"]: i["label"] for i in json.loads((V1 / "labels.json").read_text(encoding="utf-8"))}
    rows = []
    for which in ("v1", "v2"):
        for it in json.loads((V1 / f"{which}_items.json").read_text(encoding="utf-8"))["items"]:
            if it["auto_clean"] and lab[it["id"]] in ("정상", "생성 오류"):
                rows.append((which, scores[it["id"]], lab[it["id"]] == "생성 오류"))
    msg = []
    for name in ("v1", "v2", "all"):
        r = [x for x in rows if name == "all" or x[0] == name]
        s = np.array([x[1] for x in r])
        b = np.array([x[2] for x in r])
        msg.append(f"{name}: 규칙 통과 {len(r)}개(생성 오류 {b.sum()}), AUC {auc(s, b):.3f}")
    return " | ".join(msg)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=6000)
    ap.add_argument("--bs", type=int, default=128)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--out", type=Path, default=ROOT / "ml/runs/piece_quality/train/exp1")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    logf = open(args.out / "log.txt", "a")

    def log(m):
        print(m, flush=True)
        logf.write(m + "\n")
        logf.flush()

    torch.manual_seed(0)
    rng = np.random.default_rng(0)
    images, p, tr, va, nval = load_train()
    log(f"학습 조각 {len(tr)} 검증 조각 {len(va)}({nval}개 폰트 분리) 장치 {DEV}")
    model = PieceNet().to(DEV)
    log(f"파라미터 {sum(x.numel() for x in model.parameters()):,}")
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, args.lr, total_steps=args.steps)
    t0 = time.time()
    for step in range(1, args.steps + 1):
        model.train()
        x, role, jamo = batch(images, p, rng.choice(tr, args.bs), True, rng)
        loss = F.cross_entropy(model(x, role), jamo)
        opt.zero_grad()
        loss.backward()
        opt.step()
        sched.step()
        if step % 500 == 0:
            acc = accuracy(model, images, p, va)
            scores = score_v(model)
            log(f"step {step} loss {loss.item():.3f} 검증 정확도(초/중/종) {acc.round(3).tolist()} | {eval_gen(scores)} | {time.time() - t0:.0f}s")
            torch.save(model.state_dict(), args.out / f"model_{step}.pt")
            (args.out / f"scores_{step}.json").write_text(json.dumps(scores))


if __name__ == "__main__":
    main()
