"""
초성 4그룹 검증 — 받침 유무까지 넣고, 앱처럼 초성을 제자리에 그대로 재사용했을 때 폰트의 실제 초성을 얼마나 닮는가.

multi_font_validation.py·all_consonants.py는 받침 없는 가·고·과·궈만, 음절 전체 contour의 bbox 오차로 봤다.
앱(crates/font_core/src/jamo.rs `InitialGroup {vertical, has_final}`)은 {ㅏ형, ㅗ형+ㅘ형} × {받침 없음, 있음}
그룹마다 초성 하나를 원래 자리 그대로(오프셋 0) 쓴다. 여기서는 배치 3 × 받침 유무 2의 여섯 칸마다 초성을 뽑아
칸 사이에 64×64 래스터 한 칸 허용 F1(compound_finals.score)로 비교한다.

- 초성 뽑기: 같은 (중성, 종성)에 초성 ㅇ이 붙은 음절(가↔아, 간↔안)에서 ㅇ 고리를 빼고 contour를 bbox 매칭(8%)해
  남는 contour를 초성으로 본다. compound_finals의 종성 뽑기를 초성 쪽으로 뒤집은 것이다. 받침은 ㄴ(없으면 ㄱ)을
  쓴다. ㅇ 고리가 다른 획에 붙었거나(`ring_fusion`) 구멍이 하나가 아니면, 또는 초성이 다른 자모와 붙었으면
  (`broken`, 이어쓰기) 버린다. 초성 ㅇ은 기준과 같아 뺀다.
- 비교: 같은 칸(다른 중성)끼리가 기준선이다. 앱은 ㅗ형과 ㅘ형을 합치므로 ㅗ↔ㅘ가 기준선에 가깝고 ㅏ↔ㅘ보다 높아야
  한다. 받침 유무(같은 배치)가 기준선에 가까우면 받침 유무를 합칠 여지가 있다. 칸 이름은 대표 모음(ㅏ형 ㅏㅓㅣ…,
  ㅗ형 ㅗㅜㅡ…, ㅘ형 ㅘㅝㅚ…)으로 적는다.
- bbox 맞춤: 원본 초성을 대상 초성의 bbox에 맞춰 옮기고 늘린 뒤의 점수. 대상 bbox를 미리 아는 오라클이라 보정 규칙의
  근거가 아니라, 차이가 위치·크기인지 모양인지 가르는 용도다.
"""
import os
from collections import Counter, defaultdict
from functools import cache
from itertools import combinations, product

import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image

from compound_finals import (FONTS, LAYOUTS, METRICS, MATCH_THRESHOLD, syllable,
                             bbox_of, csv_row, final_contours, fmt, hangul_box, inside, mean, raster)
from decompose_recompose import bbox, get_contours, match_contours, FONT_DIR, OUT_DIR

L_CHARS = list("ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ")
REFERENCE_INITIAL = L_CHARS.index("ㅇ")
FINALS = (None, "ㄴ", "ㄱ")  # 받침 없음 / 받침 있음(ㄴ, 없으면 ㄱ). ㅇ은 기준 음절과 겹친다.
RING_SKEW = 0.6  # `ring_fusion`이 이보다 크면 ㅇ 고리에 다른 획이 붙었다
# 초성은 받침보다 중성과 맞닿아 모음 획 길이가 크게 바뀐다(Noto 고의 ㅗ 세로획은 오보다 23% 어긋남).
CHANGED_THRESHOLD = 30.0
MAX_VOWELS = 3
PNG_INITIALS = "ㄱㄲㄴㅁㅅㅈㅎ"
CELLS = [(layout, has_final) for layout, _ in LAYOUTS for has_final in (False, True)]
# 배치 이름은 실험 문서(모임꼴: 가로모임=ㅏ형)와 앱(`VowelLayout`: Vertical=ㅏ형)이 반대로 쓰므로 대표 모음으로 적는다.
SHAPE = {"세로": "ㅏ", "가로": "ㅗ", "섞임": "ㅘ"}
# `pair_kind`가 만드는 이름을 보고서 열 순서로 적는다. 둘을 함께 고쳐야 한다.
PAIR_KINDS = ["기준선(민)", "기준선(받침)",
              "ㅗ↔ㅘ(민)", "ㅗ↔ㅘ(받침)", "ㅏ↔ㅘ(민)", "ㅏ↔ㅘ(받침)", "ㅏ↔ㅗ(민)", "ㅏ↔ㅗ(받침)",
              "받침유무(ㅏ)", "받침유무(ㅗ)", "받침유무(ㅘ)"]


def pair_kind(a, b):
    """칸 쌍의 비교 종류. 받침 유무와 배치가 모두 다른 쌍은 None."""
    (la, fa), (lb, fb) = a, b
    finals = "(받침)" if fa else "(민)"
    if a == b:
        return "기준선" + finals
    if fa == fb:
        x, y = sorted((SHAPE[la], SHAPE[lb]), key="ㅏㅗㅘ".index)
        return f"{x}↔{y}{finals}"
    if la == lb:
        return f"받침유무({SHAPE[la]})"
    return None


def extractor(font, upm):
    """(음절 → 초성 contour(버리면 None), 음절 분리·버림 수)."""
    counts = Counter()

    @cache
    def contours(ch):
        return get_contours(font, ch)[0]

    @cache
    def medial_final(ref):
        """기준 음절(초성 ㅇ)에서 ㅇ 고리(구멍을 품은 가장 높은 contour와 그 구멍)를 뺀 중성·종성."""
        r = contours(ref)
        boxes = [bbox(k) for k in r]
        rings = [b for b in boxes if any(inside(o, b) and o != b for o in boxes)]
        if not rings:
            return None
        ring = max(rings, key=lambda b: b[3])
        holes = [b for b in boxes if inside(b, ring) and b != ring]
        vf = [k for k, b in zip(r, boxes) if not inside(b, ring)]
        if len(holes) != 1 or not vf or ring_fusion(ring, holes[0]) > RING_SKEW:
            return None
        return vf

    @cache
    def initial(ch, ref):
        c, vf = contours(ch), medial_final(ref)
        rest = final_contours(c, vf, upm, CHANGED_THRESHOLD) if c and vf is not None else None
        if rest is not None and broken(c, rest, vf, upm):
            rest = None
        counts["분리" if rest else "버림"] += 1
        return rest

    return initial, counts


def ring_fusion(ring, hole):
    """ㅇ 고리의 네 변 두께 중 가장 두꺼운 변이 가장 얇은 변보다 두꺼운 정도(구멍 크기 배수). 따로 쓴 ㅇ은 대부분
    0.4 이하이고 ㅏ·ㅗ가 붙은 것은 0.9 이상이다(키랑해랑체는 고리 자체가 고르지 않아 0.2~1.1로 퍼진다)."""
    sides = [hole[0] - ring[0], hole[1] - ring[1], ring[2] - hole[2], ring[3] - hole[3]]
    size = [hole[2] - hole[0], hole[3] - hole[1]] * 2
    return max((s - min(sides)) / z for s, z in zip(sides, size))


def broken(c, rest, vf, upm):
    """초성 뽑기가 다른 자모를 섞거나 잘랐는지. 기준의 중성·종성 조각이 대상에서 대응하는 contour 없이 사라졌으면
    초성에 붙은 것이고(키랑해랑체 뇐의 ㄴ+ㅗ), 초성 contour와 버린 contour가 서로를 품으면 구멍과 바깥이 갈라진
    것이다(ㅎ의 동그라미가 모음에 붙은 경우)."""
    dropped = [k for k in c if not any(k is r for r in rest)]
    for piece, (_, _, d) in zip(vf, match_contours(vf, c, upm)):
        if d > MATCH_THRESHOLD and (not dropped or match_contours([piece], dropped, upm)[0][2] > CHANGED_THRESHOLD):
            return True
    return any(inside(bbox(a), bbox(b)) or inside(bbox(b), bbox(a)) for a in rest for b in dropped)


def cell_samples(cmap, initial, l, layout_vowels, has_final):
    """(상태, [(음절, 초성 contour)]). 중성 순서대로 분리되는 음절을 최대 MAX_VOWELS개."""
    found, tried = [], False
    for v in layout_vowels:
        for t in (FINALS[1:] if has_final else FINALS[:1]):
            ch, ref = syllable(l, v, t), syllable(REFERENCE_INITIAL, v, t)
            if ord(ch) not in cmap or ord(ref) not in cmap:
                continue
            tried = True
            c = initial(ch, ref)
            if c is not None:
                found.append((ch, c))
            break
        if len(found) == MAX_VOWELS:
            break
    return ("성공" if found else "분리 실패" if tried else "음절 없음"), found


def fit(src, dst):
    """src를 dst의 bbox에 맞게 가로·세로로 옮기고 늘린다. 제자리 재사용 대신 위치·크기를 보정하면 어떨지 보는 비교."""
    (s0, t0, s1, t1), (d0, e0, d1, e1) = bbox_of(src), bbox_of(dst)
    sx, sy = (d1 - d0) / max(s1 - s0, 1.0), (e1 - e0) / max(t1 - t0, 1.0)
    return [[(d0 + (x - s0) * sx, e0 + (y - t0) * sy) for x, y in c] for c in src]


def compare(samples, box):
    """칸 쌍 종류별 점수 평균. 같은 칸은 서로 다른 중성끼리, 다른 칸은 모든 짝. 제자리와 bbox 맞춤의 F1·IoU."""
    masks = {id(c): raster(c, box) for s in samples.values() for _, c in s}

    def scores(x, y):
        """짝 하나의 모든 지표. 맞춤 래스터는 짝마다 한 번만 만든다."""
        fitted, target = raster(fit(x, y), box), masks[id(y)]
        return {k: v for suffix, m in METRICS
                for k, v in ((suffix, m(masks[id(x)], target)), (" 맞춤" + suffix, m(fitted, target)))}

    contours = {cell: [c for _, c in s] for cell, s in samples.items()}
    acc = defaultdict(list)
    for a, b in combinations(CELLS, 2):
        kind = pair_kind(a, b)
        if kind and a in contours and b in contours:
            acc[kind].append([scores(x, y) for x in contours[a] for y in contours[b]])
    for cell in CELLS:
        pairs = [scores(x, y) for x, y in combinations(contours.get(cell, []), 2)]
        if pairs:
            acc[pair_kind(cell, cell)].append(pairs)
    return {kind + key: mean(mean(p[key] for p in pairs) for pairs in groups)
            for kind, groups in acc.items() for key in groups[0][0]}


def save_png(rows, box, path):
    """행마다 초성 하나, 열마다 칸(ㅏ·ㅗ·ㅘ형 × 민·받침)의 첫 표본. 빈 칸은 회색."""
    if not rows:
        return
    cell, gap = 96, 6
    canvas = Image.new("L", (len(CELLS) * (cell + gap), len(rows) * (cell + gap)), 255)
    for i, samples in enumerate(rows):
        for j, key in enumerate(CELLS):
            s = samples.get(key)
            shade = np.where(raster(s[0][1], box, cell), 0, 230) if s else np.full((cell, cell), 180)
            canvas.paste(Image.fromarray(shade.astype(np.uint8)), (j * (cell + gap), i * (cell + gap)))
    canvas.save(path)


def main():
    lines = [csv_row("폰트", "초성", *PAIR_KINDS), "(점수는 제자리 F1)"]
    by_font, status = defaultdict(list), defaultdict(Counter)
    for label, filename in FONTS:
        path = os.path.join(FONT_DIR, filename)
        if not os.path.exists(path):
            print(f"{label}: 파일 없음, 건너뜀")
            continue
        font = TTFont(path)
        cmap, (initial, syllables) = font.getBestCmap(), extractor(font, font["head"].unitsPerEm)
        box = hangul_box(font)
        png_rows = []
        for l, ch in enumerate(L_CHARS):
            if l == REFERENCE_INITIAL:
                continue
            samples = {}
            for (layout, vowels), has_final in product(LAYOUTS, (False, True)):
                state, found = cell_samples(cmap, initial, l, vowels, has_final)
                status[label][state] += 1
                if found:
                    samples[(layout, has_final)] = found
            scores = compare(samples, box)
            if ch in PNG_INITIALS:
                png_rows.append(samples)
            if not scores:
                continue
            by_font[label].append(scores)
            lines.append(csv_row(label, ch, *(fmt(scores.get(k)) for k in PAIR_KINDS)))
        status[label].update(syllables)
        save_png(png_rows, box, os.path.join(OUT_DIR, f"initial_groups_{os.path.splitext(filename)[0]}.png"))

    def summary(title, groups, suffix=""):
        out = ["", title, f"{'':28s} {'초성':>4s} " + " ".join(f"{k:>10s}" for k in PAIR_KINDS)]
        for key, scores in groups.items():
            out.append(f"{key:28s} {len(scores):4d} "
                       + " ".join(f"{fmt(mean(s.get(k + suffix) for s in scores)):>10s}" for k in PAIR_KINDS))
        return out

    hand = {k: v for k, v in by_font.items() if "대조군" not in k and "이어쓰기" not in k}
    lines += summary("[폰트별 평균 F1]", by_font)
    totals = {"전체": [s for v in by_font.values() for s in v], "손글씨체(나눔펜 제외)": [s for v in hand.values() for s in v]}
    lines += summary("[전체 F1]", totals)
    lines += summary("[폰트별 평균 IoU]", by_font, " IoU")
    lines += summary("[전체 IoU]", totals, " IoU")
    lines += summary("[폰트별 평균 IoU, bbox 맞춤]", by_font, " 맞춤 IoU")
    lines += summary("[전체, bbox 맞춤 F1]", totals, " 맞춤")
    lines += summary("[전체, bbox 맞춤 IoU]", totals, " 맞춤 IoU")
    lines += ["", "평균은 그 비교에 쓸 칸이 모두 있는 초성끼리만 낸다. 열마다 모집단이 다를 수 있다."]
    lines += ["", "[칸 상태] (초성 18 × 배치 3 × 받침 유무 2 = 폰트당 108) / 살펴본 음절 중 초성 분리·버림"]
    for label, counts in status.items():
        lines.append(f"{label}: " + ", ".join(f"{k} {counts[k]}" for k in ("성공", "분리 실패", "음절 없음"))
                     + f" / 음절 분리 {counts['분리']}, 버림 {counts['버림']}")

    report = "\n".join(lines) + "\n"
    print(report)
    with open(os.path.join(OUT_DIR, "initial_groups_report.txt"), "w", encoding="utf-8") as f:
        f.write(report)


if __name__ == "__main__":
    main()
