"""
겹받침 11종 합성 검증 — 앱의 합성 규칙(`SlotPath::Compound`)이 폰트의 실제 겹받침을 얼마나 닮는가.

mixed_and_batchim.py는 Noto 한 폰트의 ㄳ만 bbox로 봤다. 여기서는 앱이 실제로 쓰는 변환
(crates/font_core/src/outline.rs `side_by_side`: 두 홑받침이 차지한 가로 범위를 반씩 나눠 가로로만 줄임)을
손글씨 폰트의 홑받침에 그대로 적용해, 같은 (초성, 중성)의 실제 겹받침 종성과 64×64 래스터에서 한 칸 허용 F1로 비교한다.

- 종성 뽑기: 같은 (초성, 중성)에 받침 ㅇ이 붙은 음절(예: 강)과 contour를 bbox 매칭(8%)해 남는 contour를
  종성으로 본다. 받침 없는 음절(가)과 비교하지 않는 이유는 받침 유무로 초성·중성 모양이 바뀌기 때문이다.
  ㅇ은 어느 겹받침의 재료도 아니다. 양방향 매칭 수가 다르거나 종성이 비면 분리 실패로 센다.
  기준 ㅇ에 모음 획이 붙었거나(`fused_above`) 종성이 초성·중성 높이까지 올라가면(`reach`, 이어쓰기)도
  분리 실패다. 사례마다 분리되는 초성을 찾아 쓰므로, 버린 음절 수를 폰트별로 함께 보고한다.
- 음성 대조: 두 홑받침을 줄이지 않고 겹치기, 앞뒤를 바꾼 합성.
- 양성 기준선: 같은 중성·다른 초성의 실제 겹받침끼리의 점수. 폰트가 같은 겹받침을 원래 얼마나 달리 쓰는지.
"""
import csv
import io
import os
import struct
from collections import Counter, defaultdict
from functools import cache
from itertools import combinations

import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw

from decompose_recompose import bbox, get_contours, match_contours, signed_area, FONT_DIR, OUT_DIR
from multi_font_validation import FONTS as BASE_FONTS

FONTS = BASE_FONTS + [("나눔손글씨 펜 (이어쓰기)", "NanumPenScript-Regular.ttf")]

T_CHARS = [None] + list("ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ")
V_CHARS = list("ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ")
# crates/font_core/src/jamo.rs `COMPOUND_FINALS`와 같은 표.
COMPOUND_FINALS = [
    ("ㄳ", "ㄱ", "ㅅ"), ("ㄵ", "ㄴ", "ㅈ"), ("ㄶ", "ㄴ", "ㅎ"), ("ㄺ", "ㄹ", "ㄱ"),
    ("ㄻ", "ㄹ", "ㅁ"), ("ㄼ", "ㄹ", "ㅂ"), ("ㄽ", "ㄹ", "ㅅ"), ("ㄾ", "ㄹ", "ㅌ"),
    ("ㄿ", "ㄹ", "ㅍ"), ("ㅀ", "ㄹ", "ㅎ"), ("ㅄ", "ㅂ", "ㅅ"),
]
LAYOUTS = [
    ("세로", "ㅏㅓㅣㅐㅔㅑㅕㅒㅖ"),
    ("가로", "ㅗㅜㅡㅛㅠ"),
    ("섞임", "ㅘㅝㅚㅟㅢㅙㅞ"),
]
REFERENCE_FINAL = "ㅇ"
MATCH_THRESHOLD = 8.0  # mixed_and_batchim.extra_contours와 같은 값
CHANGED_THRESHOLD = 20.0
RING_FUSION = 0.6  # `fused_above`가 이보다 크면 기준 ㅇ에 다른 획이 붙어 종성 자리를 알 수 없다
FINAL_REACH = 0.45  # `reach`가 이보다 크면 종성에 다른 자모가 섞였다
MAX_INITIALS = 3
GRID = 64  # crates/font_core/src/raster.rs와 같은 해상도


def syllable(l, v, t):
    return chr(0xAC00 + (l * 21 + V_CHARS.index(v)) * 28 + T_CHARS.index(t))


def extractor(font, upm):
    """(음절 → 종성 contour(분리 실패면 None), 분리 성공·실패 음절 수). 받침 ㄹ·ㅅ 음절은 여러 겹받침에서 다시
    쓰이므로 폰트마다 캐시한다."""
    counts = Counter()
    @cache
    def contours(ch):
        return get_contours(font, ch)[0]

    @cache
    def initial_medial(ref):
        """기준 음절에서 ㅇ(가장 낮은 contour와 그 안의 구멍)을 뺀 초성·중성. ㅇ을 먼저 빼지 않으면 ㅁ·ㅂ의 구멍이
        ㅇ의 구멍과 매칭되어 사라진다."""
        r = contours(ref)
        if not r:
            return None
        ring = bbox(min(r, key=lambda k: bbox(k)[1]))
        holes = [bbox(ri) for ri in r if inside(bbox(ri), ring) and bbox(ri) != ring]
        lv = [ri for ri in r if not inside(bbox(ri), ring)]
        if len(holes) != 1 or not lv or fused_above(ring, holes[0]) > RING_FUSION:
            return None
        return lv

    @cache
    def final(ch, ref):
        c, lv = contours(ch), initial_medial(ref)
        rest = final_contours(c, lv, upm) if c and lv is not None else None
        if rest is not None and reach(rest, lv) > FINAL_REACH:
            rest = None
        counts["분리" if rest else "버림"] += 1
        return rest

    return final, counts


def final_contours(c, lv, upm, changed_threshold=CHANGED_THRESHOLD):
    """c에서 기준 음절의 나머지 자모 lv와 매칭되지 않는 contour. 분리 실패면 None. 종성(여기)과 초성(initial_groups) 뽑기가 함께 쓴다."""
    unmatched_c = [ci for ci, (_, _, d) in zip(c, match_contours(c, lv, upm)) if d > MATCH_THRESHOLD]
    changed = [ri for ri, (_, _, d) in zip(lv, match_contours(lv, c, upm)) if d > MATCH_THRESHOLD]
    if len(c) - len(unmatched_c) != len(lv) - len(changed):
        return None
    # 받침에 따라 모양이 바뀐 초성·중성 조각은 양쪽에서 모두 매칭되지 않는다. 이와 느슨하게(changed_threshold)
    # 닮은 조각은 종성에서 뺀다.
    rest = [ci for ci in unmatched_c
            if not changed or match_contours([ci], changed, upm)[0][2] > changed_threshold]
    return rest or None


def fused_above(ring, hole):
    """ㅇ 고리 위에 다른 획이 붙은 정도(구멍 높이 배수). 고리 아래 두께만큼 구멍 위에 더한 높이를 넘는 부분이다.
    궁의 ㅜ처럼 모음 가로획이 ㅇ에 붙은 폰트에서 커진다(따로 쓴 ㅇ은 0.41 이하, 붙은 것은 0.72 이상)."""
    return (ring[3] - (hole[3] + hole[1] - ring[1])) / (hole[3] - hole[1])


def reach(final, lv):
    """종성 위 끝이 초성·중성의 가장 낮은 곳보다 올라간 정도(종성 높이 배수). 이어쓰기로 종성에 모음이 붙으면 커진다
    (분리된 폰트는 대부분 0.2 이하, 붙은 것은 0.5 이상)."""
    top, bottom = bbox_of(final)[3], bbox_of(final)[1]
    return (top - bbox_of(lv)[1]) / (top - bottom)


def bbox_of(contours):
    boxes = [bbox(c) for c in contours]
    return tuple(f(b[i] for b in boxes) for i, f in enumerate((min, min, max, max)))


def inside(a, b):
    return b[0] <= a[0] and b[1] <= a[1] and a[2] <= b[2] and a[3] <= b[3]


def bounds(contours):
    xs = [x for c in contours for x, _ in c]
    return min(xs), max(xs)


def side_by_side(front, back):
    """crates/font_core/src/outline.rs `side_by_side`의 이식."""
    (f0, f1), (b0, b1) = bounds(front), bounds(back)
    x0, x1 = min(f0, b0), max(f1, b1)
    mid = (x0 + x1) / 2

    def fit(contours, from0, from1, to0, to1):
        s = (to1 - to0) / max(from1 - from0, 1.0)
        return [[(to0 + (x - from0) * s, y) for x, y in c] for c in contours]

    return fit(front, f0, f1, x0, mid) + fit(back, b0, b1, mid, x1)


def hangul_box(font):
    """모든 한글 음절 글리프를 덮는 정사각형 (x0, y0, 변)."""
    glyf, cmap = font["glyf"], font.getBestCmap()
    boxes = []
    for cp in range(0xAC00, 0xD7A4):
        if cp in cmap:
            # 글리프를 펼치지 않고 헤더(numberOfContours, xMin, yMin, xMax, yMax)만 읽는다. 펼치면 몇 초가 걸린다.
            data = glyf.glyphs[cmap[cp]].data
            if data:
                boxes.append(struct.unpack(">hhhhh", data[:10])[1:])
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    side = max(max(b[2] for b in boxes) - x0, max(b[3] for b in boxes) - y0)
    return x0, y0, side


def raster(contours, box, n=GRID):
    """nonzero 규칙: contour마다 면적 부호로 ±1을 더한다."""
    x0, y0, side = box
    acc = np.zeros((n, n), dtype=np.int32)
    for c in contours:
        if len(c) < 3:
            continue
        img = Image.new("L", (n, n), 0)
        ImageDraw.Draw(img).polygon([((x - x0) / side * n, n - (y - y0) / side * n) for x, y in c], fill=1)
        acc += np.asarray(img, dtype=np.int32) * (1 if signed_area(c) > 0 else -1)
    return acc != 0


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def dilate(m):
    p = np.pad(m, 1)
    return np.any([p[1 + dy:1 + dy + m.shape[0], 1 + dx:1 + dx + m.shape[1]]
                   for dy in (-1, 0, 1) for dx in (-1, 0, 1)], axis=0)


def score(a, b):
    """한 칸(1/64 em)까지 어긋남을 허용하는 F1. 주 지표다. 가는 획은 한 칸만 밀려도 IoU가 크게 떨어진다."""
    if not a.any() or not b.any():
        return 0.0
    precision = (a & dilate(b)).sum() / a.sum()
    recall = (b & dilate(a)).sum() / b.sum()
    return float(2 * precision * recall / (precision + recall)) if precision + recall else 0.0


def iou(a, b):
    """보조 지표. 어긋남을 허용하지 않는다."""
    union = (a | b).sum()
    return float((a & b).sum() / union) if union else 0.0


METRICS = [("", score), (" IoU", iou)]
KINDS = ("합성", "겹치기", "뒤바꿈", "기준선")


def run_case(cmap, final, box, compound, front, back, vowels):
    """(상태, 결과). 결과는 중성 하나에서 성공한 초성들의 첫 행(PNG용)과 사례 평균 점수."""
    best = []
    tried = False
    for v in vowels:
        found = []
        for l in range(19):
            chars = [syllable(l, v, t) for t in (compound, front, back, REFERENCE_FINAL)]
            if any(ord(c) not in cmap for c in chars):
                continue
            tried = True
            real, a, b = (final(c, chars[3]) for c in chars[:3])
            if real is None or a is None or b is None:
                continue
            found.append((chars[0], real, a, b))
            if len(found) == MAX_INITIALS:
                break
        if len(found) > len(best):
            best = found
        if len(best) == MAX_INITIALS:
            break
    if not best:
        return ("분리 실패" if tried else "음절 없음"), None

    reals, per_row = [], []
    for _, real, a, b in best:
        r = raster(real, box)
        candidates = {"합성": side_by_side(a, b), "겹치기": a + b, "뒤바꿈": side_by_side(b, a)}
        rasters = {k: raster(v, box) for k, v in candidates.items()}
        reals.append(r)
        per_row.append({k + suffix: metric(r, m) for suffix, metric in METRICS for k, m in rasters.items()})
    scores = {k: mean(row[k] for row in per_row) for k in per_row[0]}
    for suffix, metric in METRICS:
        scores["기준선" + suffix] = mean([metric(x, y) for x, y in combinations(reals, 2)])
    _, real, a, b = best[0]
    first = {"real": real, "synth": side_by_side(a, b), "overlay": a + b}
    return "성공", {"chars": "".join(ch for ch, *_ in best), "first": first, "scores": scores}


def fmt(x):
    return "  -  " if x is None else f"{x:.3f}"


def csv_row(*fields):
    """보고서의 CSV 한 행. 폰트 이름에 쉼표가 있어 따옴표 처리를 csv 모듈에 맡긴다."""
    out = io.StringIO()
    csv.writer(out, lineterminator="").writerow(fields)
    return out.getvalue()


def save_png(rows, box, path):
    """행마다 한 사례: 실제 겹받침 / 합성 / 겹치기. 128px 칸."""
    if not rows:
        return
    cell, gap = 128, 8
    canvas = Image.new("L", (3 * cell + 2 * gap, len(rows) * (cell + gap)), 255)
    for i, row in enumerate(rows):
        for j, key in enumerate(("real", "synth", "overlay")):
            m = raster(row[key], box, cell)
            canvas.paste(Image.fromarray(np.where(m, 0, 230).astype(np.uint8)), (j * (cell + gap), i * (cell + gap)))
    canvas.save(path)


def main():
    columns = [k + suffix for suffix, _ in METRICS for k in KINDS]
    lines = [csv_row("폰트", "겹받침", "배치", "음절", *columns), "(점수는 F1, 이름 뒤 IoU는 IoU. 기준선은 같은 겹받침·다른 초성)"]
    by_font, by_compound, everything = defaultdict(list), defaultdict(list), []
    status = defaultdict(Counter)
    for label, filename in FONTS:
        path = os.path.join(FONT_DIR, filename)
        if not os.path.exists(path):
            print(f"{label}: 파일 없음, 건너뜀")
            continue
        font = TTFont(path)
        cmap, (final, syllables) = font.getBestCmap(), extractor(font, font["head"].unitsPerEm)
        box = hangul_box(font)
        ok = []
        for compound, front, back in COMPOUND_FINALS:
            for layout, vowels in LAYOUTS:
                state, res = run_case(cmap, final, box, compound, front, back, vowels)
                status[label][state] += 1
                if res is None:
                    lines.append(csv_row(label, compound, layout, state, *[""] * len(columns)))
                    continue
                ok.append(res["first"])
                scores = res["scores"]
                by_font[label].append(scores)
                by_compound[compound].append(scores)
                everything.append(scores)
                lines.append(csv_row(label, compound, layout, res["chars"], *(fmt(scores[k]) for k in columns)))
        status[label].update(syllables)
        save_png(ok, box, os.path.join(OUT_DIR, f"compound_{os.path.splitext(filename)[0]}.png"))

    def summary(title, groups, suffix=""):
        out = ["", title, f"{'':28s} {'사례':>4s} {'합성':>6s} {'겹치기':>6s} {'뒤바꿈':>6s} {'기준선':>6s} 합성>겹치기 기준선사례"]
        for key, scores in groups.items():
            wins = sum(1 for s in scores if s["합성" + suffix] > s["겹치기" + suffix])
            out.append(f"{key:28s} {len(scores):4d} "
                       + " ".join(f"{fmt(mean(s[k + suffix] for s in scores)):>6s}" for k in KINDS)
                       + f" {wins}/{len(scores)} {sum(s['기준선' + suffix] is not None for s in scores)}")
        return out

    lines += summary("[폰트별 평균 F1]", by_font)
    lines += summary("[겹받침별 평균 F1]", by_compound)
    lines += summary("[전체 F1]", {"전체": everything})
    lines += summary("[폰트별 평균 IoU]", by_font, " IoU")
    lines += summary("[전체 IoU]", {"전체": everything}, " IoU")
    lines += ["", "기준선은 초성을 둘 이상 찾은 사례에서만 나온다(기준선사례). 합성 평균과 모집단이 다르다."]
    lines += ["", "[사례 상태] (겹받침 11 × 배치 3 = 폰트당 33) / 살펴본 음절 중 종성 분리·버림"]
    for label, counts in status.items():
        lines.append(f"{label}: " + ", ".join(f"{k} {counts[k]}" for k in ("성공", "분리 실패", "음절 없음"))
                     + f" / 음절 분리 {counts['분리']}, 버림 {counts['버림']}")

    report = "\n".join(lines) + "\n"
    print(report)
    with open(os.path.join(OUT_DIR, "compound_final_report.txt"), "w", encoding="utf-8") as f:
        f.write(report)


if __name__ == "__main__":
    main()
