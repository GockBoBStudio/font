"""
L3 가설 검증: (1) 섞임모임이 독자적 그룹이 필요한지, 세로모임으로 퉁칠 수 있는지
             (2) 겹받침이 기존 홑받침 두 개를 조합한 것으로 재현 가능한지

기존 decompose_recompose.py의 함수(get_contours, bbox, match_contours, rasterize,
compose_side_by_side)를 재사용한다.
"""
import os
from fontTools.ttLib import TTFont
from decompose_recompose import (
    get_contours, match_contours, rasterize, compose_side_by_side, OUT_DIR, FONT_DIR
)

FONT_PATH = os.path.join(FONT_DIR, "NotoSansKR-Static400.ttf")


# ---------- 1. 섞임모임 독자성 검증 ----------

def test_mixed_group(font, upm):
    """섞임모임(과) 초성이 (a)같은 섞임모임(궈)과 (b)세로모임(고) (c)가로모임(가) 중
    어디에 가장 가까운지 정량 비교."""
    # (초성, 섞임모임 기준글자, 섞임모임 same, 세로모임, 가로모임)
    pairs = [
        ("ㄱ", "과", "궈", "고", "가"),
        ("ㄴ", "놔", "눠", "노", "나"),
        ("ㅁ", "뫄", "뭐", "모", "마"),
        ("ㅅ", "솨", "숴", "소", "사"),
        ("ㅇ", "와", "워", "오", "아"),
    ]
    print("\n=== 섞임모임 독자성 검증 (초성 기준) ===")
    lines = []
    for cho, src, mixed_same, vert, horiz in pairs:
        c_src, _ = get_contours(font, src)
        c_mixed, _ = get_contours(font, mixed_same)
        c_vert, _ = get_contours(font, vert)
        c_horiz, _ = get_contours(font, horiz)

        def avg_err(a, b):
            m = match_contours(a, b, upm)
            return sum(d for _, _, d in m) / len(m)

        e_mixed = avg_err(c_src, c_mixed)
        e_vert = avg_err(c_src, c_vert)
        e_horiz = avg_err(c_src, c_horiz)

        line = (f"초성 {cho}: {src}->{mixed_same}(섞임끼리) {e_mixed:.2f}%  "
                f"vs {src}->{vert}(세로모임) {e_vert:.2f}%  "
                f"vs {src}->{horiz}(가로모임) {e_horiz:.2f}%")
        print(" ", line)
        lines.append(line)

        imgs = [rasterize(c_src, upm), rasterize(c_mixed, upm),
                rasterize(c_vert, upm), rasterize(c_horiz, upm)]
        compose_side_by_side(imgs, [src, mixed_same, vert, horiz],
                              os.path.join(OUT_DIR, f"mixed_{cho}_{src}.png"))

    with open(os.path.join(OUT_DIR, "mixed_group_report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ---------- 2. 겹받침 = 홑받침 두 개 조합인지 검증 ----------

def extra_contours(contoursA, contoursB, upm, threshold=8.0):
    """A에는 있는데 B와 가까운 매치가 없는(=거리가 threshold% 이상인) contour들.
    받침이 추가되면서 새로 생긴 contour(=받침 자체)를 찾는 용도."""
    m = match_contours(contoursA, contoursB, upm)
    return [contoursA[i] for i, j, d in m if d > threshold]


def test_batchim_compose(font, upm):
    """겹받침(갃=ㄱ+ㅏ+ㄳ)이 홑받침 두 개(각의 종성ㄱ, 갓의 종성ㅅ)의 조합으로
    재현되는지 검증."""
    print("\n=== 겹받침 = 홑받침 조합 검증 ===")
    # (받침없음, 홑받침1, 홑받침2, 겹받침, 설명) — 겹받침 ㄳ(ㄱ+ㅅ)을 초성 다른 두 예로 검증
    cases = [
        ("가", "각", "갓", "갃", "ㄳ = ㄱ+ㅅ"),
        ("사", "삭", "삿", "삯", "ㄳ = ㄱ+ㅅ (다른 초성)"),
    ]

    lines = []
    for base, b1, b2, double, label in cases:
        c_base, _ = get_contours(font, base)
        c_b1, _ = get_contours(font, b1)
        c_b2, _ = get_contours(font, b2)
        c_double, _ = get_contours(font, double)

        ref1 = extra_contours(c_b1, c_base, upm)   # 각의 종성ㄱ만
        ref2 = extra_contours(c_b2, c_base, upm)   # 갓의 종성ㅅ만
        extra_d = extra_contours(c_double, c_base, upm)  # 갃에서 받침 부분(ㄳ 전체, 2조각 기대)

        line = f"{label}: {base}(기준) / {b1}받침contour {len(ref1)}개 / {b2}받침contour {len(ref2)}개 / {double}받침contour {len(extra_d)}개(겹받침이므로 2개 기대)"
        print(" ", line)
        lines.append(line)

        # 겹받침의 각 조각이 ref1/ref2 중 뭐와 가장 가까운지
        for k, c in enumerate(extra_d):
            def dist_to(ref_list):
                if not ref_list:
                    return None
                m = match_contours([c], ref_list, upm)
                return m[0][2]
            d1 = dist_to(ref1)
            d2 = dist_to(ref2)
            sub_line = f"   겹받침조각#{k}: {b1}의ㄱ받침과 거리 {d1}  /  {b2}의ㅅ받침과 거리 {d2}"
            print(sub_line)
            lines.append(sub_line)

        imgs = [rasterize(c_base, upm), rasterize(c_b1, upm),
                rasterize(c_b2, upm), rasterize(c_double, upm)]
        compose_side_by_side(imgs, [base, b1, b2, double],
                              os.path.join(OUT_DIR, f"batchim_{double}.png"))

    with open(os.path.join(OUT_DIR, "batchim_report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    font = TTFont(FONT_PATH)
    cmap = font.getBestCmap()
    upm = font["head"].unitsPerEm

    # 필요한 글자가 폰트에 다 있는지 사전 체크
    need = "과궈고가놔눠노나뫄뭐모마솨숴소사와워오아가각갓갃사삭삿삯"
    missing = [c for c in need if ord(c) not in cmap]
    if missing:
        print("폰트에 없는 글자:", missing)

    test_mixed_group(font, upm)
    test_batchim_compose(font, upm)
