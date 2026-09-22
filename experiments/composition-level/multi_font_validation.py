"""
다양한 손글씨 스타일 폰트 전체에 대해 "초성 4그룹(세로모임 vs 가로모임+섞임모임)"
가설이 재현되는지 검증. all_consonants.py의 단일 폰트 로직을 여러 폰트에 대해 반복.
"""
import os
from fontTools.ttLib import TTFont
from decompose_recompose import get_contours, match_contours, rasterize, compose_side_by_side, OUT_DIR, FONT_DIR

CHO = list("ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ")
JUNG = {"가": 0, "고": 8, "과": 9, "궈": 14}

FONTS = [
    ("Gaegu (손글씨/마카)", "Gaegu-Regular.ttf"),
    ("감자꽃마을체 (손글씨)", "GamjaFlower-Regular.ttf"),
    ("Hi Melody (손글씨/귀여움)", "HiMelody-Regular.ttf"),
    ("키랑해랑체 (손글씨)", "KirangHaerang-Regular.ttf"),
    ("Poor Story (손글씨)", "PoorStory-Regular.ttf"),
    ("연성체 (붓글씨풍)", "YeonSung-Regular.ttf"),
    ("Dokdo (손글씨)", "Dokdo-Regular.ttf"),
    ("주아체 (굵은 마카)", "Jua-Regular.ttf"),
    ("고운돋움 (라운드 고딕, 대조군)", "GowunDodum-Regular.ttf"),
    ("Noto Sans KR (고딕, 대조군)", "NotoSansKR-Static400.ttf"),
]


def syllable(cho_idx, jung_idx, jong_idx=0):
    return chr(0xAC00 + (cho_idx * 21 + jung_idx) * 28 + jong_idx)


def run_one_font(label, filename):
    path = os.path.join(FONT_DIR, filename)
    font = TTFont(path)
    cmap = font.getBestCmap()
    upm = font["head"].unitsPerEm

    rows = []
    for i, cho in enumerate(CHO):
        s_ga, s_go, s_gwa, s_gwo = (syllable(i, JUNG[k]) for k in ("가", "고", "과", "궈"))
        if any(ord(c) not in cmap for c in (s_ga, s_go, s_gwa, s_gwo)):
            continue
        try:
            c_gwa, _ = get_contours(font, s_gwa)
            c_gwo, _ = get_contours(font, s_gwo)
            c_go, _ = get_contours(font, s_go)
            c_ga, _ = get_contours(font, s_ga)
        except Exception:
            continue
        if not c_gwa or not c_gwo or not c_go or not c_ga:
            continue

        def avg_err(a, b):
            m = match_contours(a, b, upm)
            return sum(d for _, _, d in m) / len(m)

        e_mixed = avg_err(c_gwa, c_gwo)
        e_vert = avg_err(c_gwa, c_go)
        e_horiz = avg_err(c_gwa, c_ga)
        rows.append((cho, e_mixed, e_vert, e_horiz))

    n = len(rows)
    if n == 0:
        return label, 0, 0, None, None, None, []

    avg_mixed = sum(r[1] for r in rows) / n
    avg_vert = sum(r[2] for r in rows) / n
    avg_horiz = sum(r[3] for r in rows) / n
    closer = sum(1 for r in rows if r[3] < r[2])
    return label, n, closer, avg_mixed, avg_vert, avg_horiz, rows


def main():
    print(f"{'폰트':32s} {'표본수':>5s} {'가로가더가까운수':>10s} {'섞임끼리%':>9s} {'섞임->세로%':>10s} {'섞임->가로%':>10s}")
    lines = []
    for label, filename in FONTS:
        path = os.path.join(FONT_DIR, filename)
        if not os.path.exists(path):
            print(f"{label}: 파일 없음, 스킵")
            continue
        try:
            label2, n, closer, avg_mixed, avg_vert, avg_horiz, rows = run_one_font(label, filename)
        except Exception as e:
            print(f"{label}: 에러 {e}")
            continue
        if n == 0:
            print(f"{label}: 유효 표본 0, 스킵 (문자셋 부족 또는 분해 실패)")
            continue
        line = f"{label2:32s} {n:5d} {closer:6d}/{n:<4d} {avg_mixed:9.2f} {avg_vert:10.2f} {avg_horiz:10.2f}"
        print(line)
        lines.append(line)

    with open(os.path.join(OUT_DIR, "multi_font_report.txt"), "w", encoding="utf-8") as f:
        f.write("폰트,표본수,가로가더가까운수,섞임끼리%,섞임to세로%,섞임to가로%\n")
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
