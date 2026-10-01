"""P1: 사람 라벨이 붙은 조각(V1·V2)에 기준선 판정들의 점수를 매기고, 통과 기준의 불량률을 잰다.

판정(모두 조각과 그 원본 음절만 본다):
  rule      깔끔(slot_split의 85% 규칙)만
  ours      우리 인코더+우리 머리 음절 확률(AuxClf, 공개 가중치에는 없음)
  m0_1000   공개 인코더 + 재학습 머리(1000스텝)
  m0_3000   공개 인코더 + 재학습 머리(3000스텝)
점수는 반올림 없이 ml/runs/piece_quality/v1/scores_{name}.json에 저장한다.

실행: AUXCLF_ENC=ours|public [AUXCLF_HEAD=...] python ml/handwriting/pq_score.py <name>
"""
import json
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
import slot_auxclf_public  # noqa: F401,E402  AuxClf를 환경변수(AUXCLF_ENC, AUXCLF_HEAD)에 맞게 바꿔 끼운다
import slot_ocr as so  # noqa: E402
import slot_split as ss  # noqa: E402

V1 = ROOT / "ml/runs/piece_quality/v1"


def main() -> None:
    name = sys.argv[1]
    ocr = so.AuxClf()
    out = {}
    for which in ("v1", "v2"):
        meta = json.loads((V1 / f"{which}_items.json").read_text(encoding="utf-8"))["items"]
        data = np.load(V1 / f"{which}_items.npz")
        for i, m in enumerate(meta):
            syl, _jamo, target = so.alternatives(m["char"], m["role"])
            gray = data["syllables"][i]
            out[m["id"]] = float(ocr.target_prob(gray, syl, target, ocr.syllable_logprob))
    (V1 / f"scores_{name}.json").write_text(json.dumps(out), encoding="utf-8")
    print(f"{name}: {len(out)}개 저장, 서로 다른 값 {len(set(out.values()))}종")


if __name__ == "__main__":
    main()
