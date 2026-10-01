"""빼기 조각이 쓸 만한지 정답(폰트 부품) 없이 알려 주는 신호를 찾는다.

앱에는 정답 부품이 없다. 그래서 (대상 음절 S, 참조 음절 R, 빼기 조각 P)만으로 계산되는 값이 F1(정답과의 겹침)과 얼마나
같이 움직이는지 본다. 신호는 F1을 보지 않고 계산하고, F1은 평가에만 쓴다.

신호 (모두 정답 없이 계산):
  ink_frac    P 잉크 / S의 초성 구역 안 잉크. 너무 작으면 빼기가 초성을 지워 버린 것이다.
  in_zone     P 잉크 중 초성 구역 안 비율. 낮으면 모음 잔여물이 남은 것이다.
  n_comp      P의 덩어리 수 (초성은 보통 1~3).
  rule_ratio  P 잉크 / 지금 규칙 조각 잉크. (규칙 조각이 비었으면 0)
  removed     S 잉크 중 빼져서 사라진 비율. 크면 대상 음절과 참조 음절의 모음이 많이 겹친다는 뜻이다.
  ref_align   참조 R의 (모음+받침) 잉크와 S의 잔여 잉크(모음+받침 부분) 겹침 F1. 낮으면 R과 S의 모음 위치가 어긋난 것이다.
  ref_shift   R의 (모음+받침) 무게중심과 S의 (모음+받침) 무게중심 거리(픽셀).

실행: python ml/handwriting/pq_sub_signals.py     (pq_subtract.py ai 실행 뒤)
"""
import json
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "scripts"))
import slot_split as ss  # noqa: E402

D = ROOT / "ml/runs/piece_quality/subtract"


def f1(a: np.ndarray, b: np.ndarray) -> float:
    inter = (a & b).sum()
    return 2 * inter / max(a.sum() + b.sum(), 1)


def center(m: np.ndarray) -> np.ndarray:
    ys, xs = np.nonzero(m)
    return np.array([ys.mean(), xs.mean()]) if len(xs) else np.array([np.nan, np.nan])


def signals(s_img, r_img, rule, sub, mask_s, mask_r) -> dict:
    s_ink, r_ink = s_img < ss.INK, r_img < ss.INK
    zone_ink = (s_ink & mask_s[0]).sum()
    lab, n = ndimage.label(sub, structure=np.ones((3, 3)))
    r_vt = r_ink & ~mask_r[0]              # 참조의 모음+받침
    s_vt = s_ink & ~sub                    # 대상에서 조각을 뺀 나머지(모음+받침이어야 한다)
    return {
        "ink_frac": float(sub.sum() / max(zone_ink, 1)),
        "in_zone": float((sub & mask_s[0]).sum() / max(sub.sum(), 1)),
        "n_comp": int(n),
        "rule_ratio": float(sub.sum() / rule.sum()) if rule.any() else 0.0,
        "removed": float(1 - sub.sum() / max(s_ink.sum(), 1)),
        "ref_align": float(f1(r_vt, s_vt)),
        "ref_shift": float(np.linalg.norm(center(r_vt) - center(s_vt))),
    }


def auc(score: np.ndarray, bad: np.ndarray) -> float:
    p, q = score[bad], score[~bad]
    return float((p[:, None] < q[None, :]).mean() + 0.5 * (p[:, None] == q[None, :]).mean())


def main() -> None:
    rows = json.loads((D / "ai_rows.json").read_text(encoding="utf-8"))
    z = np.load(D / "ai_sheet_imgs.npz")
    chars = sorted({r["char"] for r in rows} | {chr(0xAC00 + 11 * 588 + (ord(r["char"]) - 0xAC00) % 588) for r in rows})
    regions = ss.noto_regions(chars)
    sig = []
    for i, r in enumerate(rows):
        ref = chr(0xAC00 + 11 * 588 + (ord(r["char"]) - 0xAC00) % 588)  # 초성 ㅇ(11번), 같은 모음·받침
        ms = ss.role_masks(*regions[r["char"]], z["syl"][i])
        mr = ss.role_masks(*regions[ref], z["ref"][i])
        sig.append(signals(z["syl"][i], z["ref"][i], z["rule"][i], z["sub"][i], ms, mr))
    (D / "ai_signals.json").write_text(json.dumps(sig), encoding="utf-8")

    f = np.array([r["f1_sub"] for r in rows])
    print(f"{len(rows)}개. F1 평균 {f.mean():.3f}")
    for th, name in ((0.5, "F1<0.5 (실패)"), (0.7, "F1<0.7 (못 씀)")):
        bad = f < th
        print(f"\n== {name}: {int(bad.sum())}개 ({bad.mean():.0%}) — 신호가 나쁜 조각을 가려내는 AUC (0.5=무의미) ==")
        for k in sig[0]:
            v = np.array([s[k] for s in sig])
            v = np.nan_to_num(v, nan=0.0)
            a = auc(v, bad)
            print(f"  {k:10s} AUC {max(a, 1 - a):.3f} ({'작을수록 나쁨' if a > 0.5 else '클수록 나쁨'})  F1과 상관 {np.corrcoef(v, f)[0, 1]:+.2f}")


if __name__ == "__main__":
    main()
