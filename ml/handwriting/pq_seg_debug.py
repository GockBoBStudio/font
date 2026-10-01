"""분할 정답 디버그: (전체 | 초성 | 중성 | 종성) 마스크를 한 줄에 그려 어디가 어긋나는지 눈으로 본다.

실행: python ml/handwriting/pq_seg_debug.py <폰트 id> <글자들> [출력.png]   예: noonnu/1049 값뭔탉
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pq_seg_data as sd  # noqa: E402
from dmfont_try import FontProcessor  # noqa: E402
from fontTools.ttLib import TTFont  # noqa: E402


def main() -> None:
    fid, chars = sys.argv[1], sys.argv[2]
    out = sys.argv[3] if len(sys.argv) > 3 else "seg_debug.png"
    path = sd.FONTS / f"{fid.replace('/', '__')}.ttf"
    rr = sd.RoleRenderer(path, FontProcessor("kor"))
    ft = TTFont(str(path))
    rows = []
    for ch in chars:
        parts = sd.composite_parts(rr.ft, rr.gs, ch)
        print(ch, "부품", [p[0] for p in parts] if parts else None, "fontmax", rr.fontmax)
        res = rr.render(ch)
        if res is None:
            continue
        full, roles = res
        tiles = [full] + roles
        rows.append(np.concatenate(tiles, 1))
    Image.fromarray(np.concatenate(rows, 0)).save(out)
    print("→", out)


if __name__ == "__main__":
    main()
