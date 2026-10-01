"""분할 정답 점검 그림: 부품이 있는 글자를 무작위로 뽑아 합 IoU가 가장 낮은 글자 6개와 무작위 3개를 (전체 | 초 | 중 | 종) 줄로 그린다.

실행: python ml/handwriting/pq_seg_worst.py <폰트 id> [출력.png] [표본=120]
"""
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_seg_data as sd  # noqa: E402
import slot_split as ss  # noqa: E402
from dmfont_try import FontProcessor  # noqa: E402


def main() -> None:
    fid = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else "seg_worst.png"
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 120
    path = sd.FONTS / f"{fid.replace('/', '__')}.ttf"
    rr = sd.RoleRenderer(path, FontProcessor("kor"))
    cand = [sd.syllable(c, v, t) for c in range(19) for v in range(21) for t in range(28)]
    random.Random(1).shuffle(cand)
    rows = []
    for ch in cand:
        if len(rows) >= n:
            break
        has_final = (ord(ch) - 0xAC00) % 28 > 0
        if not sd.parts_ok(rr.ft, rr.gs, ch, has_final):
            continue
        res = rr.render(ch)
        if res is None:
            continue
        full, roles = res
        reg = ss.noto_regions([ch])
        if ch not in reg:
            continue
        masks = ss.role_masks(*reg[ch], full)
        if masks is None:
            continue
        roles, _ = sd.order_roles(roles, masks, 3 if has_final else 2)
        union = (roles[0] < 128) | (roles[1] < 128) | (roles[2] < 128)
        ink = full < 128
        iou = (ink & union).sum() / max((ink | union).sum(), 1)
        rows.append((iou, ch, full, roles))
    rows.sort(key=lambda r: r[0])
    pick = rows[:6] + random.Random(2).sample(rows[6:], 3)
    for iou, ch, _, _ in pick:
        print(ch, f"{iou:.2f}", end="  ")
    print()
    img = np.concatenate([np.concatenate([f] + r, 1) for _, _, f, r in pick], 0)
    Image.fromarray(img).save(out)
    print("→", out)


if __name__ == "__main__":
    main()
