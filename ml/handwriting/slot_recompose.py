"""떼어 낸 AI 조각을 사용자가 쓴 자모와 다시 조합해 완성 음절로 OCR 검증한다(생성·떼기·조합을 한 번에 본다).

    cargo run -p font_core --example compose_font -- target/handwriting/ai ai36 target/handwriting/ai36_composed.ttf
    PYTORCH_ENABLE_MPS_FALLBACK=1 uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' --with scipy \
        --with scikit-image --with freetype-py --with 'transformers<5' --with torch --with torchvision --with fonttools \
        --with sconf --with tqdm --with h5py --with fire python ml/handwriting/slot_recompose.py \
        target/handwriting/ai36.ttf target/handwriting/ai36_composed.ttf --name mine --labels ml/handwriting/slot_labels_mine.json

- 사용자 자모: 조합 폰트(`compose_font`)의 음절 composite가 참조하는 슬롯 글리프(초·중·종성 순).
- AI 조각: 생성 이미지 좌표 → 폰트 좌표 변환(`dmfont_server.geometry`, 앱과 같은 값)으로 em 격자에 옮긴다.
- 시험 음절: 목표 슬롯을 갖고 나머지 슬롯을 사용자가 모두 쓴 음절 중 `N_TEST`자(OCR 토크나이저에 있는 음절,
  KS X 1001 순). 사용자 자모와
  조각을 겹쳐 그린 음절을 OCR해, 목표 역할 자모만 바꾼 음절들 중 목표의 확률(`slot_ocr`)을 낸다. 여러 자의 최솟값.
- 대상: `slot_verify`의 대표 조각(라벨로 AUC)과 `slot_ocr --select`가 고른 조각.
- 결과: ml/runs/handwriting/verify_<name>/recompose.csv, recompose.png(시험 음절, 빨강 테두리는 0.5 미만), recompose_report.txt
"""

import argparse
import collections
import csv
import json
import sys
from pathlib import Path

import numpy as np
from fontTools.pens.freetypePen import FreeTypePen
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "ml/server"))
import dmfont_server as server  # noqa: E402
import slot_ocr as so  # noqa: E402
import slot_split as ss  # noqa: E402
import slot_verify as sv  # noqa: E402

E = 256  # em 한 변 픽셀
UPM, ASCENT = 1000, 880
N_TEST = 2


class UserJamo:
    """조합 폰트에서 슬롯 → 슬롯 글리프 마스크(em 격자)."""

    def __init__(self, path: Path, slots: dict):
        font = TTFont(str(path))
        self.glyphs = font.getGlyphSet()
        glyf = font["glyf"]
        self.by_slot = {}
        for cp, name in font.getBestCmap().items():
            ch = chr(cp)
            g = glyf[name]
            if ch not in slots or not g.isComposite():
                continue
            for comp, role in zip(g.components, "LVT"):
                self.by_slot.setdefault(slots[ch][role], comp.glyphName)
        self.cache = {}

    def mask(self, slot) -> np.ndarray:
        if slot not in self.cache:
            pen = FreeTypePen(self.glyphs)
            self.glyphs[self.by_slot[slot]].draw(pen)
            k = E / UPM
            self.cache[slot] = pen.array(width=E, height=E, transform=(k, 0, 0, k, 0, (UPM - ASCENT) * k)) > 0.5
        return self.cache[slot]


def piece_on_em(piece: np.ndarray, at: tuple) -> np.ndarray:
    """생성 이미지 조각 마스크를 em 격자로 옮긴다. at = (x0, y0, sx, sy): 폰트 x = x0 + 픽셀 x·sx, y = y0 − 픽셀 y·sy."""
    x0, y0, sx, sy = at
    k = E / UPM
    img = Image.fromarray((piece * 255).astype(np.uint8))
    # 출력(em 픽셀) → 입력(생성 이미지 픽셀)
    coeffs = (1 / (k * sx), 0, -x0 / sx, 0, 1 / (k * sy), (y0 - ASCENT) / sy)
    return np.asarray(img.transform((E, E), Image.AFFINE, coeffs, resample=Image.BILINEAR)) > 127


def test_syllables(slot: str, role: str, slots: dict, user: UserJamo, ks: set, vocab: set) -> list[str]:
    """OCR 토크나이저에 있는 음절(학습 때 자주 봤을 흔한 음절), KS X 1001 순으로 고른다. 드문 음절은 OCR이 흔한 이웃으로 읽는다."""
    out = [ch for ch, s in slots.items() if s.get(role) == slot
           and all(v in user.by_slot for r, v in s.items() if r != role)]
    out.sort(key=lambda ch: (ch not in vocab, ch not in ks, ch))
    return out[:N_TEST]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ttf", type=Path, help="참고 36자 TTF(쓴 그대로)")
    ap.add_argument("composed", type=Path, help="compose_font로 만든 조합 폰트")
    ap.add_argument("--name", default=None)
    ap.add_argument("--labels", type=Path, default=None)
    ap.add_argument("--ocr", choices=["trocr", "ppocr", "auxclf"], default="trocr")
    args = ap.parse_args()
    name = args.name or args.ttf.stem
    run = ROOT / f"ml/runs/handwriting/verify_{name}"

    c = ss.collect(args.ttf)
    slots = ss.slot_table()
    user = UserJamo(args.composed, slots)
    at = server.geometry(ss.subset_ttf(args.ttf, c.refs), sorted(c.refs))
    ks = set(ss.dm.ks_x_1001())
    reps = {r["slot"]: r["syllable"] for r in csv.DictReader(open(run / "scores.csv")) if r["representative"] == "True"}
    chosen = {r["slot"]: r["chosen"] for r in csv.DictReader(open(run / "selection.csv")) if r["chosen"]}
    pieces = {(slot, ch): (role, piece) for slot, cands in c.per_slot.items() for ch, role, ok, piece in cands}

    ocr = so.make_ocr(args.ocr)
    if args.ocr == "auxclf":
        # 생성 이미지 한 변(128px)의 세로 길이(폰트 단위)를 em 격자 픽셀로. 학습 렌더링의 정사각형과 같은 크기다.
        ocr.canvas = 128 * at[3] * E / UPM
    # 흔한 음절 먼저: ko-trocr는 토크나이저에 있는 음절, PP-OCRv5는 사전이 11,172자 전부라 KS X 1001 순서만 쓴다.
    vocab = ({ch for ch in slots if ocr.tok.convert_tokens_to_ids(ch) != ocr.tok.unk_token_id}
             if args.ocr == "trocr" else set(slots))
    rows, tiles = [], []
    for kind, table in (("rep", reps), ("chosen", chosen)):
        for slot, src in sorted(table.items()):
            role, piece = pieces[slot, src]
            em_piece = piece_on_em(piece, at)
            probs, reads, raws = [], [], []
            for ch in test_syllables(slot, role, slots, user, ks, vocab):
                ink = em_piece.copy()
                for r, s in slots[ch].items():
                    if r != role:
                        ink |= user.mask(s)
                gray = np.where(ink, 0, 255).astype(np.uint8)
                syl, _, target = so.alternatives(ch, role)
                raw, pmi = ocr.target_probs(gray, syl, ocr.syllable_logprob)
                p = pmi[target]
                probs.append((ch, p))
                reads.append(f"{ch}→{syl[int(np.argmax(raw))]}:{raw[target]:.2f}")
                raws.append(raw[target])
                if kind == "chosen":
                    tiles.append((slot, ch, p, gray))
            rows.append({"kind": kind, "slot": slot, "source": src,
                         "tests": " ".join(f"{ch}:{p:.2f}" for ch, p in probs),
                         "recompose_p": min((p for _, p in probs), default=float("nan")),
                         "raw_p": min(raws, default=float("nan")), "raw_read": " ".join(reads)})

    with open(run / f"recompose_{args.ocr}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in rows)

    cell, cols = 80, 16
    sheet = Image.new("RGB", (cols * cell, ((len(tiles) + cols - 1) // cols) * (cell + 14)), "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(str(ss.guide.SOURCE), 10)
    for i, (slot, ch, p, gray) in enumerate(tiles):
        x, y = (i % cols) * cell, (i // cols) * (cell + 14)
        sheet.paste(Image.fromarray(gray).resize((cell - 4, cell - 4)), (x + 2, y))
        if p < so.OCR_PASS:
            draw.rectangle([x + 1, y, x + cell - 2, y + cell - 3], outline=(220, 0, 0), width=2)
        draw.text((x + 2, y + cell - 3), f"{ch} {p:.2f} {slot.split('(')[0]}", font=font, fill=(0, 0, 0))
    sheet.save(run / f"recompose_{args.ocr}.png")

    report = []
    rep_rows = [r for r in rows if r["kind"] == "rep"]
    untested = [r["slot"] for r in rows if np.isnan(r["recompose_p"])]
    report.append(f"시험 음절이 없는 슬롯(나머지 자모를 사용자가 안 씀): {len(set(untested))}개 {sorted(set(untested))}")
    if args.labels:
        bad = set(json.loads(args.labels.read_text()))
        tested = [r for r in rep_rows if not np.isnan(r["recompose_p"])]
        b = [-r["recompose_p"] for r in tested if r["slot"] in bad]
        g = [-r["recompose_p"] for r in tested if r["slot"] not in bad]
        below = [r for r in tested if r["recompose_p"] < so.OCR_PASS]
        report.append(f"대표 조각 {len(tested)}개(틀린 것 {len(b)}개): AUC {sv.auc(b, g):.3f}, "
                      f"0.5 미만 {len(below)}개 중 틀린 것 {sum(r['slot'] in bad for r in below)}개")
        b2 = [-r["raw_p"] for r in tested if r["slot"] in bad]
        g2 = [-r["raw_p"] for r in tested if r["slot"] not in bad]
        below2 = [r for r in tested if r["raw_p"] < so.OCR_PASS]
        report.append(f"  보정 없는 확률: AUC {sv.auc(b2, g2):.3f}, 0.5 미만 {len(below2)}개 중 틀린 것 "
                      f"{sum(r['slot'] in bad for r in below2)}개")
        report.append("틀린 조각: " + ", ".join(f"{r['slot']} {r['tests']}" for r in rep_rows if r["slot"] in bad))
    ch_rows = [r for r in rows if r["kind"] == "chosen" and not np.isnan(r["recompose_p"])]
    failed = [r for r in ch_rows if r["recompose_p"] < so.OCR_PASS]
    report.append(f"고른 조각 {len(ch_rows)}개 중 재조합 0.5 미만 {len(failed)}개: "
                  + ", ".join(f"{r['slot']} {r['tests']}" for r in failed))
    (run / f"recompose_report_{args.ocr}.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report), f"\n→ {run}", sep="")


if __name__ == "__main__":
    main()
