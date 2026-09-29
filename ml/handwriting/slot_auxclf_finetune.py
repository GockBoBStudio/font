"""M0 실험: 공개 가중치(`korean-handwriting.pth`)의 성분 인코더를 고정하고 분류기 머리(`AuxClassifier`)만 새로 학습한다.

  --with 목록은 slot_auxclf_public.py 머리말과 같다.
  python ml/handwriting/slot_auxclf_finetune.py --out <dir> [--fonts 200] [--steps 6000]

데이터: maker_split.json의 train 필체 TTF(datasets/handwriting_fonts/ttf), 필체마다 40자 부분집합 4번을 공개 코드와 같은 렌더링으로(사용자 36자와 같은 조건).
자모 종류가 고르게 나오게 초·중·종 자리 중 하나를 골라 그 자모가 든 음절을 뽑는다. 검증은 val 필체. 머리 초기값은 우리 체크포인트의 aux_clf.
결과: <out>/head.pt, <out>/log.txt
"""
import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import dmfont_try as dm  # noqa: E402
import slot_split as ss  # noqa: E402
from fontTools.ttLib import TTFont  # noqa: E402
from models import AuxClassifier  # noqa: E402
from sconf import Config  # noqa: E402

FONTS = ROOT / "datasets/handwriting_fonts/ttf"
K = dm.kor
N_CHO, N_JUNG = K.N_CHO, K.N_JUNG


def sample_chars(glyphs: list[str], n: int, rng: random.Random) -> list[str]:
    by = {}
    for ch in glyphs:
        for r, i in enumerate(K.decompose(ch)):
            by.setdefault((r, i), []).append(ch)
    keys = list(by)
    return list({rng.choice(by[rng.choice(keys)]) for _ in range(n * 2)})[:n]


def build(styles: list[str], subsets: int, rng: random.Random, log) -> list[tuple[np.ndarray, tuple]]:
    data = []
    for s in styles:
        path = FONTS / f"{s.replace('/', '__')}.ttf"
        try:
            glyphs = [c for c in path.with_suffix(".txt").read_text(encoding="utf-8") if 0xAC00 <= ord(c) <= 0xD7A3]
            for _ in range(subsets):
                chars = sample_chars(glyphs, 40, rng)
                imgs = dm.render(ss.subset_ttf(path, "".join(chars)))
                for ch, im in imgs.items():
                    if not hasattr(im, 'size'):
                        continue
                    data.append((np.asarray(im, dtype=np.uint8), K.decompose(ch)))
        except Exception as e:  # 깨진 폰트는 건너뛴다
            log(f"skip {s}: {e!r}")
    return data


def addrs(ids: torch.Tensor) -> torch.Tensor:
    return ids + torch.tensor([0, N_CHO, N_CHO + N_JUNG])


@torch.no_grad()
def evaluate(enc, clf, data, dev, bs=128):
    hit = np.zeros(3)
    off = [0, N_CHO, N_CHO + N_JUNG]
    n = [N_CHO, N_JUNG, K.N_JONG]
    for i in range(0, len(data), bs):
        chunk = data[i:i + bs]
        x = torch.from_numpy(np.stack([c[0] for c in chunk]).astype(np.float32) / 127.5 - 1)[:, None].to(dev)
        z = clf(enc(x)[-1].flatten(0, 1)).view(len(chunk), 3, -1).cpu()
        for j, (_, ids) in enumerate(chunk):
            for r in range(3):
                hit[r] += int(z[j, r, off[r]:off[r] + n[r]].argmax()) == ids[r]
    return hit / len(data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--fonts", type=int, default=200)
    ap.add_argument("--subsets", type=int, default=4)
    ap.add_argument("--steps", type=int, default=6000)
    ap.add_argument("--bs", type=int, default=64)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--init", choices=["ours", "scratch"], default="ours")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    logf = open(args.out / "log.txt", "a")

    def log(m):
        print(m, flush=True)
        logf.write(m + "\n")
        logf.flush()

    rng = random.Random(0)
    torch.manual_seed(0)
    split = json.loads((ROOT / "ml/splits/maker_split.json").read_text())
    train_styles = rng.sample(split["train"], min(args.fonts, len(split["train"])))
    t0 = time.time()
    train = build(train_styles, args.subsets, rng, log)
    val = build(split["val"], 2, rng, log)
    log(f"render {time.time()-t0:.0f}s train {len(train)} val {len(val)}")

    cfg = Config(str(dm.VENDOR / "cfgs/kor.yaml"))
    gen = dm.MACore(1, cfg["C"], 1, **cfg.get("g_args", {}), n_comps=K.N_COMPONENTS, n_comp_types=3, language="kor")
    gen.load_state_dict(torch.load(dm.CKPT)["generator_ema"])
    enc = gen.component_encoder.to(dm.DEVICE).eval()
    for p in enc.parameters():
        p.requires_grad_(False)
    clf = AuxClassifier(gen.mem_shape[0], K.N_COMPONENTS, **cfg["ac_args"])
    if args.init == "ours":
        clf.load_state_dict(torch.load(ROOT / "ml/runs/pod_stage2/eval_68000.pth")["aux_clf"])
    clf = clf.to(dm.DEVICE)
    opt = torch.optim.Adam(clf.parameters(), lr=args.lr, betas=(0.0, 0.9))
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, args.steps)

    log(f"val(before) init={args.init}: {evaluate(enc, clf.eval(), val, dm.DEVICE)}")
    for step in range(1, args.steps + 1):
        clf.train()
        batch = rng.sample(train, args.bs)
        x = torch.from_numpy(np.stack([b[0] for b in batch]).astype(np.float32) / 127.5 - 1)[:, None].to(dm.DEVICE)
        # 굵기·위치 변화 흉내: 밝기 반전 없이 살짝 이동만
        if rng.random() < 0.5:
            x = torch.roll(x, shifts=(rng.randint(-3, 3), rng.randint(-3, 3)), dims=(2, 3))
        y = addrs(torch.tensor([b[1] for b in batch])).flatten().to(dm.DEVICE)
        with torch.no_grad():
            f = enc(x)[-1].flatten(0, 1)
        loss = F.cross_entropy(clf(f), y)
        opt.zero_grad()
        loss.backward()
        opt.step()
        sched.step()
        if step % 200 == 0:
            log(f"step {step} loss {loss.item():.4f} {time.time()-t0:.0f}s")
        if step % 1000 == 0 or step == args.steps:
            log(f"val step {step}: {evaluate(enc, clf.eval(), val, dm.DEVICE)}")
            torch.save(clf.state_dict(), args.out / "head.pt")


if __name__ == "__main__":
    main()
