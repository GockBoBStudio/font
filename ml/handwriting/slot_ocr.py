"""떼어 낸 자모 조각을 한국어 OCR로 검증한다(`slot_verify.py`의 형태 점수와 비교). OCR은 `ddobokki/ko-trocr`
(Apache-2.0, AI Hub 다양한 형태 한글 문자·행정 문서로 학습, 글자 단위 토크나이저에 조합형 자모도 있음).

    PYTORCH_ENABLE_MPS_FALLBACK=1 uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' --with scipy \
        --with 'transformers<5' --with torch --with torchvision --with fonttools --with sconf --with tqdm --with h5py \
        --with fire python ml/handwriting/slot_ocr.py <참고 ttf> --name mine --labels ml/handwriting/slot_labels_mine.json

`slot_verify.py`를 먼저 돌려 대표 조각(`verify_<name>/scores.csv`)을 정해 둔다. 대표 조각마다 두 점수를 낸다.
- `syllable`(생성 검사): 조각을 떼어 낸 음절 이미지가 목표 자모로 읽히는가. 같은 역할 자모만 바꾼 음절들(초성 19,
  중성 21, 종성 28) 중 목표의 확률.
- `piece`(떼기 검사): 조각만 흰 바탕에 두었을 때 목표 자모(호환 자모 ㄱ·ㅏ·ㄵ 등)로 읽히는가. 같은 역할 자모들 중 목표의 확률.
확률은 문장을 강제로 넣은 로그 확률이다. 음절은 완성형 토큰과 조합형 자모 열(NFD) 두 표기의 합으로 본다
(모델은 주로 자모 열로 내고, 토크나이저에 없는 음절이 8,616자다). `prior`면 빈 이미지에서의 로그 확률을 뺀다.
결과: ml/runs/handwriting/verify_<name>/ocr_<ocr>.csv, ocr_<ocr>_report.txt (`--ocr trocr|ppocr`)
"""

import argparse
import csv
import json
import sys
import unicodedata
from pathlib import Path

import numpy as np
import torch
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import slot_split as ss  # noqa: E402
import slot_verify as sv  # noqa: E402

MODEL = "ddobokki/ko-trocr"
DEVICE = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
L_COUNT, V_COUNT, T_COUNT = 19, 21, 28
OCR_PASS = 0.5
MAX_TRIES = 8
SIZE_MAX = 1.0  # 음절 대비 조각 넓이 비율의 로그 차이(`slot_verify` size). 약 2.7배


def compose(l, v, t) -> str:
    return chr(0xAC00 + (l * V_COUNT + v) * T_COUNT + t)


def compat(ch: str) -> str:
    """조합형 자모 → 호환 자모(ㄱ, ㅏ, ㄵ)."""
    return unicodedata.normalize("NFKC", ch)


class Ocr:
    def __init__(self):
        from transformers import AutoTokenizer, TrOCRProcessor, VisionEncoderDecoderModel
        self.proc = TrOCRProcessor.from_pretrained(MODEL)
        self.tok = AutoTokenizer.from_pretrained(MODEL)
        self.model = VisionEncoderDecoderModel.from_pretrained(MODEL).to(DEVICE).eval()
        self.start = self.model.config.decoder_start_token_id
        self.blank = self.encode(np.full((128, 128), 255, np.uint8))

    @torch.no_grad()
    def encode(self, gray: np.ndarray):
        h, w = gray.shape
        side = int(max(h, w) * 1.3)
        canvas = Image.new("L", (side, side), 255)
        canvas.paste(Image.fromarray(gray), ((side - w) // 2, (side - h) // 2))
        pv = self.proc(images=canvas.convert("RGB"), return_tensors="pt").pixel_values.to(DEVICE)
        return self.model.encoder(pixel_values=pv).last_hidden_state

    @torch.no_grad()
    def logprob(self, enc, texts: list[str]) -> np.ndarray:
        """텍스트마다 강제 입력 로그 확률(끝 토큰 포함). 토큰에 [UNK]가 있으면 -inf."""
        # 디코더는 시작 토큰(=[CLS]) 다음에 [CLS]를 한 번 더 내고 글자, [SEP] 순으로 낸다(생성 결과로 확인).
        seqs = [self.tok(t).input_ids for t in texts]
        n, m = len(seqs), max(len(s) for s in seqs)
        labels = torch.full((n, m), -100, dtype=torch.long)
        for i, s in enumerate(seqs):
            labels[i, :len(s)] = torch.tensor(s)
        dec_in = torch.cat([torch.full((n, 1), self.start), labels[:, :-1].clamp(min=0)], 1).to(DEVICE)
        out = self.model.decoder(input_ids=dec_in, encoder_hidden_states=enc.expand(n, -1, -1))
        lp = out.logits.log_softmax(-1).cpu()
        tok = lp.gather(2, labels.clamp(min=0).unsqueeze(-1)).squeeze(-1)
        total = (tok * (labels != -100)).sum(1).numpy()
        unk = np.array([self.tok.unk_token_id in s for s in seqs])
        return np.where(unk, -np.inf, total)

    def syllable_logprob(self, enc, syllables: list[str]) -> np.ndarray:
        a = self.logprob(enc, syllables)
        b = self.logprob(enc, [unicodedata.normalize("NFD", s) for s in syllables])
        return np.logaddexp(a, b)

    def target_prob(self, gray, texts, target_index, score, prior=True) -> float:
        """점수(`prior`면 빈 이미지 사전확률을 뺀 것)로 소프트맥스한 목표 확률."""
        return self.target_probs(gray, texts, score)[1 if prior else 0][target_index]

    def target_probs(self, gray, texts, score) -> tuple[np.ndarray, np.ndarray]:
        """(사전확률 보정 없는 확률, 보정한 확률). 둘 다 `texts` 위 소프트맥스."""
        enc = self.encode(gray)
        raw = score(enc, texts)
        out = []
        for s in (raw, raw - score(self.blank, texts)):
            s = np.where(np.isfinite(s), s, -1e9)
            p = np.exp(s - s.max())
            out.append(p / p.sum())
        return out[0], out[1]


class PpOcr:
    """PaddleOCR `korean_PP-OCRv5_mobile_rec`(Apache-2.0, ONNX 13MB, 한글 음절 11,172자 전부). CTC라 언어 사전확률이 없다.
    `Ocr`과 같은 방식으로 쓴다: 후보 문자열마다 CTC 로그 확률을 내고 후보들 위에서 소프트맥스한다."""

    REPO = "PaddlePaddle/korean_PP-OCRv5_mobile_rec_onnx"
    H, W = 48, 320

    def __init__(self):
        import onnxruntime as ort
        import yaml
        from huggingface_hub import hf_hub_download
        self.session = ort.InferenceSession(hf_hub_download(self.REPO, "inference.onnx"), providers=["CPUExecutionProvider"])
        cfg = yaml.safe_load(open(hf_hub_download(self.REPO, "inference.yml"), encoding="utf-8"))
        chars = cfg["PostProcess"]["character_dict"]
        # CTCLabelDecode: 0은 공백 클래스(blank), 사전 뒤에 띄어쓰기 한 칸이 붙는다.
        self.index = {ch: i + 1 for i, ch in enumerate(chars)}

    def encode(self, gray: np.ndarray) -> np.ndarray:
        """글자 이미지 → 프레임별 클래스 확률 [T, C]. PaddleOCR 인식 전처리(높이 48, 비율 유지, 너비 320까지 0으로 채움).
        여백은 두지 않는다(사용자 36자에서 여백 0이 18/36, 30%가 11/36으로 가장 잘 읽었다)."""
        h, w = gray.shape
        side = max(h, w)
        canvas = Image.new("L", (side, side), 255)
        canvas.paste(Image.fromarray(gray), ((side - w) // 2, (side - h) // 2))
        width = min(self.W, int(np.ceil(self.H * canvas.width / canvas.height)))
        img = np.asarray(canvas.convert("RGB").resize((width, self.H), Image.BILINEAR), dtype=np.float32)[:, :, ::-1]
        img = (img / 255 - 0.5) / 0.5
        x = np.zeros((1, 3, self.H, self.W), np.float32)
        x[0, :, :, :width] = img.transpose(2, 0, 1)
        return self.session.run(None, {self.session.get_inputs()[0].name: x})[0][0]

    def ctc_logprob(self, probs: np.ndarray, text: str) -> float:
        """CTC 전방 알고리즘으로 log P(text | 이미지)."""
        if any(ch not in self.index for ch in text):
            return -np.inf
        labels = [0]
        for ch in text:
            labels += [self.index[ch], 0]
        lp = np.log(np.maximum(probs, 1e-30))
        alpha = np.full(len(labels), -np.inf)
        alpha[0], alpha[1] = lp[0, 0], lp[0, labels[1]]
        for t in range(1, len(lp)):
            prev = alpha.copy()
            for s in range(len(labels)):
                a = prev[s]
                if s >= 1:
                    a = np.logaddexp(a, prev[s - 1])
                if s >= 2 and labels[s] != 0 and labels[s] != labels[s - 2]:
                    a = np.logaddexp(a, prev[s - 2])
                alpha[s] = a + lp[t, labels[s]]
        return float(np.logaddexp(alpha[-1], alpha[-2]))

    def syllable_logprob(self, probs, texts: list[str]) -> np.ndarray:
        return np.array([self.ctc_logprob(probs, t) for t in texts])

    logprob = syllable_logprob

    def target_probs(self, gray, texts, score) -> tuple[np.ndarray, np.ndarray]:
        s = score(self.encode(gray), texts)
        s = np.where(np.isfinite(s), s, -1e9)
        p = np.exp(s - s.max())
        p /= p.sum()
        return p, p

    def target_prob(self, gray, texts, target_index, score, prior=True) -> float:
        return float(self.target_probs(gray, texts, score)[0][target_index])

    def read(self, gray) -> str:
        """탐욕 CTC 디코딩(확인용)."""
        best = self.encode(gray).argmax(1)
        chars = {i: ch for ch, i in self.index.items()}
        out, last = [], 0
        for k in best:
            if k != last and k != 0 and k in chars:
                out.append(chars[k])
            last = k
        return "".join(out)


class AuxClf:
    """DM-Font 학습에 들어 있는 자모 분류기(`models/aux_classifier.py`). 공개 가중치에는 없고, 우리가 RunPod에서
    68,000회 학습한 체크포인트(`CKPT`)에 있다. 음절 이미지 → 성분 인코더(학습 때 같이 쓴 비-EMA 생성기의 것) → 초·중·종성
    자리마다 68개 자모(초 19 + 중 21 + 종 28) 분류. 후보 음절들이 바꾼 역할의 자모 확률만 모아 소프트맥스한다."""

    CKPT = ROOT / "ml/runs/pod_stage2/eval_68000.pth"

    def __init__(self):
        import dmfont_try as dm
        from models import AuxClassifier
        from sconf import Config
        cfg = Config(str(dm.VENDOR / "cfgs/kor.yaml"))
        ckpt = torch.load(self.CKPT)
        gen = dm.MACore(1, cfg["C"], 1, **cfg.get("g_args", {}), n_comps=dm.kor.N_COMPONENTS, n_comp_types=3,
                        language="kor")
        gen.load_state_dict(ckpt["generator"])
        self.encoder = gen.component_encoder.to(dm.DEVICE).eval()
        self.clf = AuxClassifier(gen.mem_shape[0], dm.kor.N_COMPONENTS, **cfg["ac_args"])
        self.clf.load_state_dict(ckpt["aux_clf"])
        self.clf = self.clf.to(dm.DEVICE).eval()
        self.device = dm.DEVICE
        self.offset = [0, dm.kor.N_CHO, dm.kor.N_CHO + dm.kor.N_JUNG]

    # 128×128이 아닌 이미지(재조합 음절)를 넣을 때 쓸 정사각형 한 변(픽셀). 학습 렌더링은 글자마다 꽉 채우지 않고
    # 폰트 전체의 최대 글자 크기 정사각형 가운데에 둔다(글자마다 채우면 Howl 자리별 정확도가 98% → 78%로 떨어진다).
    canvas = None

    def to_input(self, gray: np.ndarray) -> np.ndarray:
        """DM-Font 입력 모양. 생성 이미지(128×128)는 그대로 쓰고, 그 밖은 잉크 상자를 잘라 `canvas` 정사각형 가운데에 둔다."""
        if gray.shape == (128, 128):
            return gray
        ys, xs = np.nonzero(gray < 128)
        if len(xs) == 0:
            return np.full((128, 128), 255, np.uint8)
        crop = gray[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        side = max(max(crop.shape), int(self.canvas or 0))
        canvas = Image.new("L", (side, side), 255)
        canvas.paste(Image.fromarray(crop), ((side - crop.shape[1]) // 2, (side - crop.shape[0]) // 2))
        return np.asarray(canvas.resize((128, 128), Image.BILINEAR))

    @torch.no_grad()
    def logits(self, gray: np.ndarray) -> np.ndarray:
        """[3, 68] 자리별 로짓."""
        x = torch.from_numpy(self.to_input(gray).astype(np.float32) / 127.5 - 1.0)[None, None].to(self.device)
        feats = self.encoder(x)[-1][0]  # [3, C, H, W]
        return self.clf(feats).cpu().numpy()

    def target_probs(self, gray, texts, score=None):
        cps = [ord(t) - 0xAC00 for t in texts]
        parts = [(k // 588, (k % 588) // 28, k % 28) for k in cps]
        role = next(r for r in range(3) if parts[0][r] != parts[1][r])
        z = self.logits(gray)[role, [self.offset[role] + p[role] for p in parts]]
        p = np.exp(z - z.max())
        p /= p.sum()
        return p, p

    def target_prob(self, gray, texts, target_index, score=None, prior=True) -> float:
        if not all(0xAC00 <= ord(t[0]) <= 0xD7A3 and len(t) == 1 for t in texts):
            return 0.5  # 자모 하나만 있는 이미지(조각 단독)는 이 분류기의 입력이 아니다.
        return float(self.target_probs(gray, texts)[0][target_index])

    syllable_logprob = logprob = None


def make_ocr(name: str):
    return {"ppocr": PpOcr, "auxclf": AuxClf}.get(name, Ocr)()


def alternatives(ch: str, role: str) -> tuple[list[str], list[str], int]:
    """(같은 역할만 바꾼 음절들, 그 역할의 호환 자모들, 목표 번호). 종성은 '없음'을 뺀 27종."""
    l, v, t, _ = ss.decompose(ch)
    if role == "L":
        syl = [compose(k, v, t) for k in range(L_COUNT)]
        jamo = [compat(chr(0x1100 + k)) for k in range(L_COUNT)]
        return syl, jamo, l
    if role == "V":
        syl = [compose(l, k, t) for k in range(V_COUNT)]
        jamo = [compat(chr(0x1161 + k)) for k in range(V_COUNT)]
        return syl, jamo, v
    syl = [compose(l, v, k) for k in range(1, T_COUNT)]
    jamo = [compat(chr(0x11A7 + k)) for k in range(1, T_COUNT)]
    return syl, jamo, t - 1


def select(c, ocr, reps_scores: dict, run: Path) -> None:
    """슬롯마다 깔끔한 후보를 일치도 순으로 보며, 크기 비율 차이 `SIZE_MAX` 이하이고 음절 OCR 목표 확률이
    `OCR_PASS` 이상인 첫 후보를 고른다. 없으면 사용자에게 요청할 슬롯이다."""
    by_slot, chosen = {}, {}
    for slot in sorted(c.missing):
        cands = [(ch, role, piece, reps_scores[slot, ch]) for ch, role, ok, piece in c.per_slot.get(slot, [])
                 if ok and (slot, ch) in reps_scores]
        cands.sort(key=lambda x: float(x[3]["agree_bad"]))
        by_slot[slot], chosen[slot] = [], None
        # 일치도가 좋은 순서로 OCR을 돌려 처음 통과한 후보를 고른다. 슬롯당 최대 `MAX_TRIES`개.
        for ch, role, piece, score in cands[:MAX_TRIES]:
            if float(score["size"]) > SIZE_MAX:
                continue
            syl, _, target = alternatives(ch, role)
            p = ocr.target_prob(np.asarray(c.images[ch]), syl, target, ocr.syllable_logprob)
            r = {"slot": slot, "syllable": ch, "ocr": p, "size": float(score["size"]), "piece": piece}
            by_slot[slot].append(r)
            if p >= OCR_PASS:
                chosen[slot] = r
                break
    with open(run / "selection.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["slot", "tried", "tried_ocr", "chosen", "ocr", "size"])
        for slot in sorted(c.missing):
            cands = by_slot.get(slot, [])
            r = chosen[slot]
            w.writerow([slot, len(cands), " ".join(f"{x['syllable']}:{x['ocr']:.2f}" for x in cands),
                        r["syllable"] if r else "", round(r["ocr"], 3) if r else "", round(r["size"], 3) if r else ""])
    # 검토 시트: 슬롯마다 고른 조각과 출처 음절. 빨강은 통과 후보 없음(사용자 요청).
    from PIL import ImageDraw, ImageFont
    order = sorted(c.missing)
    cell, cols = 72, 8
    sheet = Image.new("RGB", (cols * cell * 2, ((len(order) + cols - 1) // cols) * (cell + 14)), "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(str(ss.guide.SOURCE), 11)
    for i, slot in enumerate(order):
        x, y = (i % cols) * cell * 2, (i // cols) * (cell + 14)
        r = chosen[slot]
        if r:
            sheet.paste(Image.fromarray(np.where(sv.fit(r["piece"]), 0, 255).astype(np.uint8)).resize((cell - 4, cell - 4)), (x + 2, y))
            sheet.paste(Image.fromarray(np.asarray(c.images[r["syllable"]])).resize((cell - 4, cell - 4)), (x + cell + 2, y))
            draw.text((x + 2, y + cell - 3), f"{i} {slot} {r['syllable']}", font=font, fill=(0, 0, 0))
        else:
            draw.text((x + 2, y + cell // 2), f"{i} {slot} 요청", font=font, fill=(220, 0, 0))
    sheet.save(run / "selection.png")
    n_req = sum(r is None for r in chosen.values())
    print(f"선택: 빠진 슬롯 {len(order)}개 중 통과 후보가 있는 {len(order) - n_req}개, 사용자 요청 {n_req}개")
    print("요청: " + ", ".join(s for s, r in chosen.items() if r is None))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ttf", type=Path)
    ap.add_argument("--name", default=None)
    ap.add_argument("--labels", type=Path, default=None)
    ap.add_argument("--select", action="store_true", help="모든 후보를 OCR로 걸러 슬롯마다 조각을 고른다")
    ap.add_argument("--ocr", choices=["trocr", "ppocr", "auxclf"], default="trocr")
    args = ap.parse_args()
    name = args.name or args.ttf.stem
    run = ROOT / f"ml/runs/handwriting/verify_{name}"
    reps = {r["slot"]: r["syllable"] for r in csv.DictReader(open(run / "scores.csv")) if r["representative"] == "True"}

    c = ss.collect(args.ttf)
    ocr = make_ocr(args.ocr)
    if args.select:
        scores = {(r["slot"], r["syllable"]): r for r in csv.DictReader(open(run / "scores.csv"))}
        return select(c, ocr, scores, run)
    rows = []
    for slot, cands in c.per_slot.items():
        for ch, role, ok, piece in cands:
            if reps.get(slot) != ch:
                continue
            syl, jamo, target = alternatives(ch, role)
            source = np.asarray(c.images[ch])
            ys, xs = np.nonzero(piece)
            alone = np.where(piece, 0, 255).astype(np.uint8)[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
            rows.append({
                "slot": slot, "syllable": ch, "role": role,
                "syllable_p": ocr.target_prob(source, syl, target, ocr.syllable_logprob),
                "syllable_raw": ocr.target_prob(source, syl, target, ocr.syllable_logprob, prior=False),
                "syllable_tok": ocr.target_prob(source, syl, target, ocr.logprob, prior=False),
                "piece_p": ocr.target_prob(alone, jamo, target, ocr.logprob),
            })
    for r in rows:
        r["both_p"] = min(r["syllable_p"], r["piece_p"])
    rows.sort(key=lambda r: r["slot"])
    with open(run / f"ocr_{args.ocr}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        # 점수는 반올림하지 않는다. 확률이 0·1 근처에 몰려 4자리로 자르면 순위가 동점이 돼 AUC를 다시 계산할 수 없다.
        w.writerows({k: (repr(v) if isinstance(v, float) else v) for k, v in r.items()} for r in rows)

    report = [f"대표 조각 {len(rows)}개, 판정 {args.ocr}"]
    if args.labels:
        bad = set(json.loads(args.labels.read_text()))
        for k in ("syllable_p", "syllable_raw", "syllable_tok", "piece_p", "both_p"):
            b = [-r[k] for r in rows if r["slot"] in bad]
            g = [-r[k] for r in rows if r["slot"] not in bad]
            ranked = sorted(rows, key=lambda r: r[k])
            caught = [len({r["slot"] for r in ranked[:m]} & bad) for m in (11, 20, 30)]
            below = [r for r in rows if r[k] < 0.5]
            report.append(f"  {k:11s} AUC {sv.auc(b, g):.3f}  하위 11/20/30개 중 틀린 것 {caught}  "
                          f"0.5 미만 {len(below)}개 중 틀린 것 {sum(r['slot'] in bad for r in below)}개")
        report.append("틀린 조각의 점수: " + ", ".join(
            f"{r['slot']} {r['syllable_p']:.2f}/{r['syllable_raw']:.2f}/{r['piece_p']:.2f}" for r in rows if r["slot"] in bad))
    (run / f"ocr_{args.ocr}_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report), f"\n→ {run}", sep="")


if __name__ == "__main__":
    main()
