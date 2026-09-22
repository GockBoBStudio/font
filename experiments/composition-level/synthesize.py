"""
결정적 증거 생성: 가(초성ㄱ)의 초성 contour를 실제로 뽑아서
1) 같은 그룹(가로모임/민글자)인 거의 초성 자리에 이식 -> 합성거 vs 진짜거
2) 다른 그룹(세로모임/민글자)인 고의 초성 자리에 강제 이식 -> 합성고 vs 진짜고
로 렌더링해서, 왜 모임꼴 그룹을 나눠야 하는지를 눈으로 보여준다.

'초성 contour' 식별: 가와 거를 겹쳐서 bbox가 거의 일치하는 contour = 초성.
"""
import os
from fontTools.ttLib import TTFont
from decompose_recompose import get_contours, bbox, rasterize, compose_side_by_side, OUT_DIR, FONT_DIR

FONT_PATH = os.path.join(FONT_DIR, "NotoSansKR-Static400.ttf")


def find_initial_contours(contours_src, contours_same, upm, threshold_pct=5.0):
    """src와 same(같은그룹) 사이에서 bbox가 threshold 이내로 거의 같은 contour = 초성으로 판정."""
    idxs = []
    for i, ca in enumerate(contours_src):
        ba = bbox(ca)
        for cb in contours_same:
            bb = bbox(cb)
            d = sum(abs(x - y) for x, y in zip(ba, bb)) / upm * 100
            if d < threshold_pct:
                idxs.append(i)
                break
    return idxs


def replace_contours(base_contours, base_initial_idxs, donor_initial_contours):
    """base_contours에서 초성 자리(base_initial_idxs)를 donor의 초성 contour로 치환."""
    result = []
    donor_iter = iter(donor_initial_contours)
    for i, c in enumerate(base_contours):
        if i in base_initial_idxs:
            try:
                result.append(next(donor_iter))
                continue
            except StopIteration:
                pass
        result.append(c)
    return result


def run():
    font = TTFont(FONT_PATH)
    upm = font["head"].unitsPerEm

    c_ga, _ = get_contours(font, "가")   # 기준(사용자가 실제로 쓴 글자라고 가정)
    c_geo, _ = get_contours(font, "거")  # 같은 그룹 타겟(가로모임/민글자)
    c_go, _ = get_contours(font, "고")   # 다른 그룹 타겟(세로모임/민글자)

    # 가-거 비교로 "초성 ㄱ" contour 인덱스를 가 쪽에서 식별
    ga_initial_idxs = find_initial_contours(c_ga, c_geo, upm)
    print("가에서 식별된 초성(ㄱ) contour 인덱스:", ga_initial_idxs)
    donor_initial = [c_ga[i] for i in ga_initial_idxs]

    # 거 쪽에서도 동일 방식으로 초성 자리를 식별(거 자신을 기준으로, 가와 비교해 매칭)
    geo_initial_idxs = find_initial_contours(c_geo, c_ga, upm)
    go_initial_idxs = find_initial_contours(c_go, c_ga, upm, threshold_pct=50.0)  # 다른 그룹은 매칭 안 될 걸 보여주는 목적이라 임계값 완화

    # 1) 같은 그룹: 거의 초성 자리에 가의 초성을 이식
    synth_geo = replace_contours(c_geo, geo_initial_idxs, donor_initial)
    # 2) 다른 그룹: 고의 초성 자리에 가의 초성을 강제 이식(원래 자리가 다르므로 어색해질 것)
    synth_go = replace_contours(c_go, go_initial_idxs, donor_initial)

    imgs1 = [rasterize(c_ga, upm), rasterize(synth_geo, upm), rasterize(c_geo, upm)]
    compose_side_by_side(imgs1, ["가(원본)", "합성 거(가의ㄱ재사용)", "거(진짜)"],
                          os.path.join(OUT_DIR, "synth_same_group_거.png"))

    imgs2 = [rasterize(c_ga, upm), rasterize(synth_go, upm), rasterize(c_go, upm)]
    compose_side_by_side(imgs2, ["가(원본)", "합성 고(가의ㄱ강제이식)", "고(진짜)"],
                          os.path.join(OUT_DIR, "synth_diff_group_고.png"))

    print("완료: output/synth_same_group_거.png, output/synth_diff_group_고.png")


if __name__ == "__main__":
    run()
