"""앱으로 쓴 실제 손글씨로 공개 DM-Font 한국어 체크포인트를 시험한다(ML_PLAN 「앱 먼저」 확인 실험).

    cargo run -p font_core --example export_written -- <저장소>/experiment experiment ml/runs/handwriting/written.ttf
    PYTORCH_ENABLE_MPS_FALLBACK=1 uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' \
        --with torch --with torchvision --with fonttools --with sconf --with tqdm --with h5py --with fire python ml/handwriting/dmfont_try.py \
        ml/runs/handwriting/written.ttf [--refs 36] [--seed 0]

- 쓴 음절을 공개 코드의 렌더링(글자 외곽 상자 기준, 128×128)으로 그린다. 학습 데이터와 같은 방식이어야 한다.
- 쓴 음절 중 K자를 참고로 고른다. 먼저 초·중·종성을 모두 덮도록 탐욕으로 고르고, 모자라면 무작위로 채운다.
- 나머지 쓴 음절은 정답이 있으므로 생성해 SSIM을 재고 나란히 그린다. 참고가 덮는 KS X 1001 음절 전체도 만든다.
- 결과: ml/runs/handwriting/dm_<K>/ (compare.png, sentences.png, glyphs/, report.txt)
"""

import argparse
import functools
import io
import random
import sys
from pathlib import Path

import numpy as np
import torch
from fontTools.ttLib import TTFont
from PIL import Image, ImageFont

ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / "ml/vendor/dmfont"
sys.path.insert(0, str(VENDOR))

DEVICE = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
torch.Tensor.cuda = lambda self, *a, **k: self.to(DEVICE)
torch.nn.Module.cuda = lambda self, *a, **k: self.to(DEVICE)
torch.load = functools.partial(torch.load, map_location="cpu", weights_only=False)

from datasets import kor_decompose as kor  # noqa: E402
from models import MACore  # noqa: E402
from scripts.prepare_dataset import FontProcessor  # noqa: E402
from sconf import Config  # noqa: E402
from ssim import ssim  # noqa: E402

CKPT = ROOT / "ml/runs/pretrained/korean-handwriting.pth"
SENTENCES = ["다람쥐 헌 쳇바퀴에 타고파", "키스의 고유조건은 입술끼리 만나야 하고", "안녕하세요 반갑습니다", "오늘 날씨가 참 맑고 좋네요"]


def ks_x_1001() -> list[str]:
    out = []
    for cp in range(0xAC00, 0xD7A4):
        # 파이썬 euc-kr 코덱은 완성형 밖 음절을 8바이트 조합 순서열로 바꿔 주므로 2바이트인 것만 센다
        if len(chr(cp).encode("euc-kr")) == 2:
            out.append(chr(cp))
    return out


def render(ttf: bytes) -> dict[str, Image.Image]:
    """공개 코드와 같은 렌더링. fontmaxsize는 폰트에 있는 모든 한글 음절로 정한다."""
    proc = FontProcessor("kor")
    font = ImageFont.truetype(io.BytesIO(ttf), proc.font_size)
    chars = sorted(chr(c) for c in TTFont(io.BytesIO(ttf)).getBestCmap() if 0xAC00 <= c <= 0xD7A3)
    fontmaxsize = max(max(proc.get_charsize(ch, font)) for ch in chars)
    return {ch: proc.render_center_no_offset(ch, font, fontmaxsize, size=128, margin=0) for ch in chars}


def comps(ch: str) -> set[tuple[int, int]]:
    return set(enumerate(kor.decompose(ch)))


def pick_refs(chars: list[str], k: int, seed: int) -> list[str]:
    """초·중·종성을 모두 덮을 때까지 가장 많이 새로 덮는 음절을 고르고, K자까지 무작위로 채운다."""
    rng = random.Random(seed)
    pool = chars[:]
    rng.shuffle(pool)
    goal = set().union(*(comps(c) for c in pool))
    refs, covered = [], set()
    while covered != goal and len(refs) < k:
        best = max(pool, key=lambda c: len(comps(c) - covered))
        refs.append(best)
        covered |= comps(best)
        pool.remove(best)
    refs += pool[: max(0, k - len(refs))]
    return refs


def to_tensor(img: Image.Image) -> torch.Tensor:
    return torch.from_numpy(np.asarray(img, dtype=np.float32) / 127.5 - 1.0)[None]


def to_image(t: torch.Tensor) -> Image.Image:
    return Image.fromarray(((t.squeeze().clamp(-1, 1) + 1) * 127.5).byte().numpy())


def load_gen() -> MACore:
    cfg = Config(str(VENDOR / "cfgs/kor.yaml"))
    gen = MACore(1, cfg["C"], 1, **cfg.get("g_args", {}), n_comps=kor.N_COMPONENTS, n_comp_types=3, language="kor")
    gen.load_state_dict(torch.load(CKPT)["generator_ema"])
    return gen.to(DEVICE).eval()


@torch.no_grad()
def generate(gen: MACore, refs: dict[str, Image.Image], targets: list[str], batch: int = 64) -> dict[str, Image.Image]:
    gen.reset_dynamic_memory()
    ref_chars = list(refs)
    ids = torch.zeros(len(ref_chars), dtype=torch.long)
    comp_ids = torch.as_tensor([kor.decompose(c) for c in ref_chars])
    imgs = torch.stack([to_tensor(refs[c]) for c in ref_chars])
    gen.encode_write(ids.cuda(), comp_ids.cuda(), imgs.cuda(), reset_dynamic_memory=False)
    out = {}
    for i in range(0, len(targets), batch):
        chunk = targets[i : i + batch]
        t_ids = torch.zeros(len(chunk), dtype=torch.long)
        t_comp = torch.as_tensor([kor.decompose(c) for c in chunk])
        for ch, img in zip(chunk, gen.read_decode(t_ids.cuda(), t_comp.cuda()).cpu()):
            out[ch] = to_image(img)
    return out


def grid(rows: list[list[Image.Image]], cell: int = 64) -> Image.Image:
    w = max(len(r) for r in rows)
    canvas = Image.new("L", (w * cell, len(rows) * cell), 255)
    for y, row in enumerate(rows):
        for x, img in enumerate(row):
            canvas.paste(img.resize((cell, cell)), (x * cell, y * cell))
    return canvas


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ttf", type=Path)
    ap.add_argument("--refs", type=int, default=36)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    written = render(args.ttf.read_bytes())
    chars = list(written)
    refs = pick_refs(chars, args.refs, args.seed)
    covered = set().union(*(comps(c) for c in refs))
    held = [c for c in chars if c not in refs]
    held_ok = [c for c in held if comps(c) <= covered]
    full = [c for c in ks_x_1001() if comps(c) <= covered]

    gen = load_gen()
    out = generate(gen, {c: written[c] for c in refs}, sorted(set(held_ok) | set(full)))

    scores = [ssim(to_tensor(out[c])[None], to_tensor(written[c])[None], val_range=2).item() for c in held_ok]
    run = ROOT / f"ml/runs/handwriting/dm_{args.refs}"
    (run / "glyphs").mkdir(parents=True, exist_ok=True)
    for ch, img in out.items():
        img.save(run / "glyphs" / f"{ord(ch):04X}.png")

    # 정답 비교: 위 줄 실제로 쓴 글자, 아래 줄 생성. 16자씩 끊는다.
    rows = []
    for i in range(0, len(held_ok), 16):
        part = held_ok[i : i + 16]
        rows += [[written[c] for c in part], [out[c] for c in part], []]
    grid(rows).save(run / "compare.png")
    grid([[written[c] for c in refs]]).save(run / "refs.png")
    blank = Image.new("L", (128, 128), 255)
    grid([[out.get(c, written.get(c, blank)) if c != " " else blank for c in s] for s in SENTENCES]).save(
        run / "sentences.png"
    )

    report = [
        f"쓴 음절 {len(chars)}자, 참고 {len(refs)}자: {''.join(refs)}",
        f"참고가 덮는 자모 {len(covered)}개(초·중·종성 종류별 합)",
        f"정답 있는 생성 {len(held_ok)}자(참고가 못 덮는 {len(held) - len(held_ok)}자 제외), SSIM 평균 {np.mean(scores):.4f}",
        f"KS X 1001 중 생성 가능 {len(full)}자",
    ]
    (run / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report), f"\n→ {run}", sep="")


if __name__ == "__main__":
    main()
