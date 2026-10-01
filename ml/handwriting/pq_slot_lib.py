"""슬롯 데이터(slot_data/) 읽기와 슬롯 일치도 계산 공용 코드.

일치도 변형(후보 조각끼리 IoU 평균, 잉크 상자로 맞춰 32×32):
  raw    원래
  dil    조각을 2픽셀 굵힌 뒤(획이 가는 스타일 대비)
  ratio  raw를 폰트의 슬롯 점수 중앙값으로 나눈 값(폰트마다 다른 기준선을 없앰)
앱 기준 k개 후보: 슬롯마다 후보 중 k개를 고정 시드로 뽑는다(앱의 candidate_plan은 Rust라 같은 선택은 아니다).
"""
import json
import random
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "ml/runs/piece_quality/slot_data"
MIN_PX = 20
KEY_FONTS = ["noonnu/1805", "google/grandifloraone", "noonnu/913", "manual/hangria/HealthsetGothicTTF"]


def fonts() -> list:
    return sorted(p.stem.replace("__", "/") for p in DATA.glob("*.json"))


def load(font: str) -> dict:
    stem = font.replace("/", "__")
    z = np.load(DATA / f"{stem}.npz")
    meta = json.loads((DATA / f"{stem}.json").read_text(encoding="utf-8"))
    d = {k: z[k] for k in z.files}
    d.update(meta)
    d["font"] = font
    return d


def piece(d: dict, m: int) -> np.ndarray:
    """후보 m의 모델 조각(bool 128×128)."""
    bits = d["pred"][d["cand_syl"][m], d["cand_role"][m]]
    return np.unpackbits(bits)[:128 * 128].reshape(128, 128).astype(bool)


def norm(p: np.ndarray, dilate: int = 0) -> np.ndarray:
    if dilate:
        p = ndimage.binary_dilation(p, iterations=dilate)
    ys, xs = np.nonzero(p)
    crop = Image.fromarray((p[ys.min():ys.max() + 1, xs.min():xs.max() + 1] * 255).astype(np.uint8))
    return np.asarray(crop.resize((32, 32))) > 127


def slot_candidates(d: dict) -> dict:
    """슬롯 번호 → 조각이 너무 작지 않은 후보 번호들."""
    out = {}
    for m in range(len(d["cand_syl"])):
        if piece(d, m).sum() >= MIN_PX:
            out.setdefault(int(d["cand_slot"][m]), []).append(m)
    return out


def agreement(pieces: list, dilate: int = 0):
    """(후보별 점수 리스트, 슬롯 점수, 중앙값 후보 위치). 후보가 2개 미만이면 (None, None, 0)."""
    if len(pieces) < 2:
        return None, None, 0
    ns = [norm(p, dilate) for p in pieces]
    per = [float(np.mean([(a & b).sum() / max((a | b).sum(), 1) for j, b in enumerate(ns) if j != i])) for i, a in enumerate(ns)]
    return per, float(np.mean(per)), int(np.argmax(per))


def pick_k(cands: list, k: int, seed: int) -> list:
    return list(cands) if len(cands) <= k else random.Random(seed).sample(cands, k)
