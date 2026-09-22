"""
19개 초성 전체에 대해 섞임모임 vs 가로모임 vs 세로모임 오차를 측정해
"4그룹(세로 vs 가로+섞임)"과 "6그룹(가로/세로/섞임 각각 독립)" 중 무엇이 나은지
정량적으로 결정하기 위한 전체 자음 일반화 테스트.

유니코드 조합 공식으로 초성 19개 x 중성 4개(가/고/과/궈) 음절을 직접 생성한다
(실존 단어 여부와 무관하게 폰트가 지원하는 모든 완성형 음절은 유효한 글리프임).
"""
import os
from fontTools.ttLib import TTFont
from decompose_recompose import get_contours, match_contours, rasterize, compose_side_by_side, OUT_DIR, FONT_DIR

FONT_PATH = os.path.join(FONT_DIR, "NotoSansKR-Static400.ttf")

CHO = list("ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ")  # 초성 19개, 유니코드 순서
JUNG = {"가": 0, "고": 8, "과": 9, "궈": 14}  # 중성 인덱스


def syllable(cho_idx, jung_idx, jong_idx=0):
    return chr(0xAC00 + (cho_idx * 21 + jung_idx) * 28 + jong_idx)


def run():
    font = TTFont(FONT_PATH)
    cmap = font.getBestCmap()
    upm = font["head"].unitsPerEm

    rows = []
    for i, cho in enumerate(CHO):
        s_ga = syllable(i, JUNG["가"])
        s_go = syllable(i, JUNG["고"])
        s_gwa = syllable(i, JUNG["과"])
        s_gwo = syllable(i, JUNG["궈"])

        missing = [c for c in (s_ga, s_go, s_gwa, s_gwo) if ord(c) not in cmap]
        if missing:
            print(f"{cho}: 폰트에 없는 글자 {missing}, 스킵")
            continue

        c_gwa, _ = get_contours(font, s_gwa)
        c_gwo, _ = get_contours(font, s_gwo)
        c_go, _ = get_contours(font, s_go)
        c_ga, _ = get_contours(font, s_ga)

        def avg_err(a, b):
            m = match_contours(a, b, upm)
            return sum(d for _, _, d in m) / len(m)

        e_mixed = avg_err(c_gwa, c_gwo)   # 섞임끼리
        e_vert = avg_err(c_gwa, c_go)     # 섞임->세로
        e_horiz = avg_err(c_gwa, c_ga)    # 섞임->가로

        rows.append((cho, e_mixed, e_vert, e_horiz))
        print(f"초성 {cho}: 섞임끼리 {e_mixed:6.2f}%  섞임->세로 {e_vert:6.2f}%  섞임->가로 {e_horiz:6.2f}%"
              f"  {'[가로에 더 가까움]' if e_horiz < e_vert else '[세로가 더 가까움 -- 예외]'}")

    # 집계
    n = len(rows)
    avg_mixed = sum(r[1] for r in rows) / n
    avg_vert = sum(r[2] for r in rows) / n
    avg_horiz = sum(r[3] for r in rows) / n
    closer_to_horiz = sum(1 for r in rows if r[3] < r[2])
    outliers = [r[0] for r in rows if r[3] >= r[2]]

    summary = (
        f"\n=== 19개 초성 전체 집계 ===\n"
        f"평균 섞임끼리 오차: {avg_mixed:.2f}%\n"
        f"평균 섞임->세로모임 오차: {avg_vert:.2f}%\n"
        f"평균 섞임->가로모임 오차: {avg_horiz:.2f}%\n"
        f"가로모임이 세로모임보다 가까운 초성: {closer_to_horiz}/{n}\n"
        f"예외(세로모임이 더 가깝거나 비슷한) 초성: {outliers if outliers else '없음'}\n"
    )
    print(summary)

    with open(os.path.join(OUT_DIR, "all_consonants_report.txt"), "w", encoding="utf-8") as f:
        f.write("초성,섞임끼리,섞임to세로,섞임to가로\n")
        for r in rows:
            f.write(f"{r[0]},{r[1]:.2f},{r[2]:.2f},{r[3]:.2f}\n")
        f.write(summary)

    # 예외 초성이 있으면 시각화
    for cho in outliers:
        i = CHO.index(cho)
        s_gwa, s_go, s_ga = syllable(i, JUNG["과"]), syllable(i, JUNG["고"]), syllable(i, JUNG["가"])
        c_gwa, _ = get_contours(font, s_gwa)
        c_go, _ = get_contours(font, s_go)
        c_ga, _ = get_contours(font, s_ga)
        imgs = [rasterize(c_gwa, upm), rasterize(c_go, upm), rasterize(c_ga, upm)]
        compose_side_by_side(imgs, [s_gwa, s_go, s_ga],
                              os.path.join(OUT_DIR, f"outlier_{cho}.png"))


if __name__ == "__main__":
    run()
