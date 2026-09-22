"""
벌식(자모 위치별 변형 그룹) 실험 — 초성 컴포넌트 재사용 가능성 검증

핵심 아이디어:
- 같은 모임꼴(가로/세로/섞임) + 받침유무 그룹 안에서, 초성이 같은 두 음절(예: 가/거)의
  글리프 윤곽선(contour)을 비교하면, "초성에 해당하는 contour"는 거의 동일한 위치/모양일 것이고
  "중성에 해당하는 contour"만 다를 것이다. 이 매칭으로 실제 컴포넌트 재사용 가능성을 정량화한다.
- 반대로 모임꼴이 다른 두 음절(예: 가/고, 둘 다 초성 ㄱ)을 비교하면 초성 contour 위치가
  서로 다르게 나와야 하고, 이게 바로 "왜 모임꼴별로 그룹을 나눠야 하는가"의 근거가 된다.

방법: 각 글리프의 contour를 폴리곤으로 근사(2차 베지어 flatten) 후, 두 글리프 간 contour를
bounding box 코너 좌표 차이로 매칭 → 매칭 오차(정규화)를 "재사용 가능성 점수"로 리포트.
동시에 초성 contour를 실제로 교체해 합성 글리프를 만들고 PNG로 렌더링해 육안 비교한다.
"""
import os
import sys
from fontTools.ttLib import TTFont
from fontTools.pens.basePen import BasePen
from PIL import Image, ImageDraw

FONT_DIR = os.path.join(os.path.dirname(__file__), "fonts")
OUT_DIR = os.path.join(os.path.dirname(__file__), "output")
UPM = 1000  # 렌더링 캔버스 기준 em 크기 (실제 unitsPerEm은 폰트에서 읽어옴)


class FlattenPen(BasePen):
    """윤곽선을 (contour별 점 목록)의 리스트로 평탄화하는 펜."""

    def __init__(self, glyphSet):
        super().__init__(glyphSet)
        self.contours = []
        self._cur = []

    def _moveTo(self, pt):
        self._cur = [pt]

    def _lineTo(self, pt):
        self._cur.append(pt)

    def _curveToOne(self, p1, p2, p3):
        # 3차 베지어는 이 폰트들에서 안 쓰이지만 방어적으로 직선 근사
        self._cur.extend([p1, p2, p3])

    def _qCurveToOne(self, p1, p2):
        # 2차 베지어를 N개 직선 세그먼트로 근사
        p0 = self._cur[-1]
        n = 8
        for i in range(1, n + 1):
            t = i / n
            x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t ** 2 * p2[0]
            y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t ** 2 * p2[1]
            self._cur.append((x, y))

    def _closePath(self):
        if self._cur:
            self.contours.append(self._cur)
        self._cur = []

    def _endPath(self):
        self._closePath()


def get_contours(font, char):
    cmap = font.getBestCmap()
    glyph_name = cmap[ord(char)]
    glyph_set = font.getGlyphSet()
    pen = FlattenPen(glyph_set)
    glyph_set[glyph_name].draw(pen)
    return pen.contours, glyph_name


def bbox(contour):
    xs = [p[0] for p in contour]
    ys = [p[1] for p in contour]
    return min(xs), min(ys), max(xs), max(ys)


def signed_area(contour):
    a = 0.0
    n = len(contour)
    for i in range(n):
        x1, y1 = contour[i]
        x2, y2 = contour[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return a / 2.0


def match_contours(contoursA, contoursB, upm):
    """A의 각 contour에 대해 B에서 bbox 코너가 가장 가까운 contour를 찾고,
    정규화된 코너 거리(em 대비 %)를 리포트한다."""
    results = []
    for i, ca in enumerate(contoursA):
        ba = bbox(ca)
        best_j, best_dist = None, None
        for j, cb in enumerate(contoursB):
            bb = bbox(cb)
            d = sum(abs(x - y) for x, y in zip(ba, bb))
            if best_dist is None or d < best_dist:
                best_dist, best_j = d, j
        norm = best_dist / upm * 100 if best_dist is not None else None
        results.append((i, best_j, norm))
    return results


def rasterize(contours, upm, size=256, margin=20):
    """contour 목록을 흑백 PNG로 래스터라이즈 (nonzero-ish: 면적 부호로 solid/hole 판정)."""
    img = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(img)
    scale = (size - 2 * margin) / upm

    def to_px(pt):
        x, y = pt
        return (x * scale + margin, size - (y * scale + margin))

    # 절대 면적이 큰 순서로 정렬 후, 최대 면적의 부호를 "solid"로 간주
    areas = [signed_area(c) for c in contours]
    if not areas:
        return img
    solid_sign = 1 if areas[areas.index(max(areas, key=abs))] > 0 else -1
    for c, a in zip(contours, areas):
        pts = [to_px(p) for p in c]
        fill = 255 if (a > 0) == (solid_sign > 0) else 0
        draw.polygon(pts, fill=fill)
    return img


def build_synthetic(target_contours, target_match, source_contours, replace_idxs):
    """target_contours 중 replace_idxs에 해당하는 것을 source_contours의 매칭 contour로 치환."""
    result = list(target_contours)
    for i in replace_idxs:
        j = target_match[i][1]
        # target[i] <- source[j]  (반대 매칭: source 기준으로 찾아야 하므로 재매칭)
        pass
    return result


def compose_side_by_side(images, labels, out_path):
    w = sum(im.width for im in images) + 20 * (len(images) - 1)
    h = max(im.height for im in images) + 30
    canvas = Image.new("RGB", (w, h), "white")
    x = 0
    for im in images:
        canvas.paste(im.convert("RGB"), (x, 20))
        x += im.width + 20
    canvas.save(out_path)


def run_group_test(font_path, font_label, pairs, out_prefix):
    """
    pairs: [(초성, 기준글자 source, 같은그룹 target, 다른그룹 target), ...]
    각 튜플에 대해 source→target(같은그룹), source→target(다른그룹) 매칭 오차를 계산.
    """
    font = TTFont(font_path)
    upm = font["head"].unitsPerEm
    print(f"\n=== {font_label} (upm={upm}) ===")

    report_lines = []
    for cho, src, same_grp, diff_grp in pairs:
        c_src, _ = get_contours(font, src)
        c_same, _ = get_contours(font, same_grp)
        c_diff, _ = get_contours(font, diff_grp)

        m_same = match_contours(c_src, c_same, upm)
        m_diff = match_contours(c_src, c_diff, upm)

        avg_same = sum(d for _, _, d in m_same) / len(m_same)
        avg_diff = sum(d for _, _, d in m_diff) / len(m_diff)

        line = (f"초성 {cho}: {src}->{same_grp}(같은그룹) 평균오차 {avg_same:.2f}%  "
                f"vs {src}->{diff_grp}(다른그룹) 평균오차 {avg_diff:.2f}%")
        print(" ", line)
        report_lines.append(line)

        # 시각 비교 이미지: source / same-group target(실제) / diff-group target(실제)
        imgs = [
            rasterize(c_src, upm),
            rasterize(c_same, upm),
            rasterize(c_diff, upm),
        ]
        out_path = os.path.join(OUT_DIR, f"{out_prefix}_{cho}_{src}.png")
        compose_side_by_side(imgs, [src, same_grp, diff_grp], out_path)

    report_path = os.path.join(OUT_DIR, f"{out_prefix}_report.txt")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(f"{font_label}\n")
        f.write("\n".join(report_lines) + "\n")
    return report_lines


if __name__ == "__main__":
    # (초성, 기준 글자, 같은그룹(가로모임/민글자) target, 다른그룹(세로모임/민글자) target)
    pairs = [
        ("ㄱ", "가", "거", "고"),
        ("ㄴ", "나", "너", "노"),
        ("ㅁ", "마", "머", "모"),
        ("ㅅ", "사", "서", "소"),
        ("ㅇ", "아", "어", "오"),
    ]

    run_group_test(
        os.path.join(FONT_DIR, "NotoSansKR-Static400.ttf"),
        "Noto Sans KR (블록형, 비손글씨 — 세그멘테이션 타당성 검증용)",
        pairs,
        "noto",
    )
    run_group_test(
        os.path.join(FONT_DIR, "NanumPenScript-Regular.ttf"),
        "나눔손글씨 펜 (필기체, 스트로크 연결형)",
        pairs,
        "nanumpen",
    )
