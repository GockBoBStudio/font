# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools", "pillow", "numpy"]
# ///
"""
모음 묶음 실험 1단계 — 폰트마다 "초성·종성 조각이 모음에 따라 얼마나 달라지는가"를 재서 캐시(pkl)로 저장한다.

실행: uv run vg_measure.py [--cache DIR] [--only 이름조각] [--limit N] [--jobs N]
(2단계 vg_analyze.py가 이 캐시를 읽어 거리행렬·군집·보고서·PNG를 만든다.)

모음 표기: 이 파일의 모음은 모두 유니코드 자모 이름 그대로다(ㅏㅐㅑ… 21개). FINDINGS의 "가로모임/세로모임"은 쓰지 않는다.

두 층(tier)
- 정확(E): 음절 글리프가 [초성, 중성, (종성)] 부품 참조(composite)인 폰트. 부품의 글리프 이름+변환(오프셋)이 곧
  "폰트 디자이너가 그 모음에서 쓴 초성 조각"이라 분할 없이 정확하다. 조각 식별자(identity)로 "같은 부품을 제자리에
  재사용하는 모음끼리" 분할표를 만들고, 조각 윤곽으로 아래 지표도 잰다.
- 윤곽 근사(O): 그 외 11,172자 폰트. 기존 기계를 그대로 쓴다 — 초성은 `initial_groups.extractor`(같은 (중성, 종성)의
  초성 ㅇ 음절에서 ㅇ 고리를 빼고 bbox 8% 매칭해 남는 contour), 종성은 `compound_finals.extractor`(받침 ㅇ 음절과 매칭).
  ㅇ은 기준 자모라 초성·종성 ㅇ은 잴 수 없다(정확 층에서만 잰다). 분리 실패(이어쓰기·ring_fusion·broken)는 그 칸을 비운다.

칸마다 모음 21개 조각을 뽑아 모음 쌍(V1,V2)마다 3지표를 저장한다.
  0 제자리 F1: 두 조각을 오프셋 0으로 64×64에 그려 한 칸 허용 F1(앱이 제자리 재사용할 때 겪는 실제 오차 = 1-F1).
  1 bbox 맞춤 F1: 한쪽 조각을 다른 쪽 bbox에 옮기고 늘린 뒤의 F1을 양방향 평균(모양만의 차이).
  2 bbox 거리: 네 변 x0,y0,x1,y1 차이의 평균을 한글 칸 한 변(hangul_box side)으로 나눈 값(위치·크기 차이).
"""
import argparse
import csv
import hashlib
import glob
import os
import pickle
import sys
import time
import traceback
from itertools import combinations
from multiprocessing import Pool

import numpy as np
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from compound_finals import (T_CHARS, V_CHARS, bbox_of, hangul_box, raster, score, syllable)  # noqa: E402
from decompose_recompose import FlattenPen  # noqa: E402
from initial_groups import L_CHARS, REFERENCE_INITIAL, extractor as initial_extractor, fit  # noqa: E402
from compound_finals import extractor as final_extractor  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
DATA = os.path.join(REPO, "datasets", "handwriting_fonts")
NV = len(V_CHARS)  # 21
FINAL_INITIALS = [L_CHARS.index(c) for c in "ㄱㄴㅅ"]  # 종성 조각은 이 세 초성 아래에서 잰다(초성 ㅇ 아님)
HF_FINALS = ("ㄴ", "ㄱ")  # 받침 있는 초성 칸의 받침(없으면 ㄱ). initial_groups와 같다.
FINAL_IDX = [i for i in range(1, len(T_CHARS)) if T_CHARS[i] != "ㅇ"]  # 외곽 근사 층 종성 26개
MIN_RENDERABLE = 11100


# ---------------------------------------------------------------- 폰트 목록
def font_list():
    """[(id, path, maker, name, source)]. manifest use==base ∧ ttf_report 11,172자 + 정확 층 후보(composite) + 실험 폰트."""
    man = {r["file"]: r for r in csv.DictReader(open(os.path.join(DATA, "manifest.csv"), encoding="utf-8"))}
    out = []
    for r in csv.DictReader(open(os.path.join(DATA, "ttf_report.csv"), encoding="utf-8")):
        m = man.get(r["source_file"])
        if not m or m["use"] != "base":
            continue
        out.append(dict(id=r["out_file"].replace("ttf/", "").replace(".ttf", ""), path=os.path.join(DATA, r["out_file"]),
                        maker=m["maker"], name=m["name"], renderable=int(r["hangul_renderable"] or 0),
                        style=m["style"], lic=m["license_ofl"][:20], src="ttf"))
    known = {m["sha256"] for m in man.values()}
    for f in sorted(glob.glob(os.path.join(HERE, "fonts", "*.ttf"))):
        h = hashlib.sha256(open(f, "rb").read()).hexdigest()
        if h in known or "Regular.ttf" == os.path.basename(f) and "NotoSansKR-Regular" in f:
            continue  # manifest에 있는 폰트는 위에서 이미 들어감 / NotoSansKR-Regular는 Static400과 중복
        out.append(dict(id="exp__" + os.path.basename(f)[:-4], path=f, maker="experiments", name=os.path.basename(f),
                        renderable=11172, style="experiments", lic="", src="exp"))
    return out


# ---------------------------------------------------------------- 정확 층
def piece_contours(gs, name, transform):
    pen = FlattenPen(gs)
    gs[name].draw(TransformPen(pen, transform))
    return pen.contours


def composite_parts(font, gs, ch):
    """음절이 부품 2~3개 composite이면 [(글리프이름, 변환)] 아니면 None."""
    cm = font.getBestCmap()
    if ord(ch) not in cm:
        return None
    g = gs[cm[ord(ch)]]
    rec = RecordingPen()
    g.draw(rec)
    comps = [v for op, v in rec.value if op == "addComponent"]
    if not 2 <= len(comps) <= 3 or len(comps) != len(rec.value):
        return None
    return [(n, tuple(round(x, 3) for x in t)) for n, t in comps]


def is_composite_font(font, gs):
    """가·고·각·곡 등 표본 음절 대부분이 (초,중[,종]) 순의 부품 참조인가."""
    ok = tot = 0
    for l in (0, 2, 9, 12):
        for v in (0, 8, 9, 20):
            for t in (0, 1, 4):
                tot += 1
                p = composite_parts(font, gs, syllable(l, V_CHARS[v], T_CHARS[t]))
                ok += bool(p) and len(p) == (2 if t == 0 else 3)
    return ok / tot


def exact_measure(font, gs, box):
    """정확 층: 부품 참조에서 초성·종성 조각을 그대로 읽는다."""
    side = box[2]
    ids_i = -np.ones((len(L_CHARS), 2, NV), dtype=np.int32)  # 조각 식별자(폰트 안에서 붙인 번호), -1 없음
    ids_f = -np.ones((len(L_CHARS), len(T_CHARS), NV), dtype=np.int32)
    gids_i, gids_f = ids_i.copy(), ids_f.copy()  # 글리프 이름만(오프셋 무시)의 식별자
    intern, gintern = {}, {}
    pieces_i, pieces_f = {}, {}

    def get(l, v, t, role):
        p = composite_parts(font, gs, syllable(l, V_CHARS[v], T_CHARS[t]))
        if not p or len(p) != (2 if t == 0 else 3):
            return None
        return p[0] if role == "L" else p[-1]

    def ident(key):
        return intern.setdefault(key, len(intern))

    for l in range(len(L_CHARS)):
        for v in range(NV):
            for hf in (0, 1):
                key = None
                for t in ([0] if not hf else [T_CHARS.index(c) for c in HF_FINALS]):
                    key = get(l, v, t, "L")
                    if key:
                        break
                if key:
                    ids_i[l, hf, v] = ident(key)
                    gids_i[l, hf, v] = gintern.setdefault(key[0], len(gintern))
                    pieces_i[(l, hf, v)] = key
    for l in range(len(L_CHARS)):
        for t in range(1, len(T_CHARS)):
            for v in range(NV):
                key = get(l, v, t, "T")
                if key:
                    ids_f[l, t, v] = ident(key)
                    gids_f[l, t, v] = gintern.setdefault(key[0], len(gintern))
                    if l in FINAL_INITIALS:
                        pieces_f[(l, t, v)] = key
    cache = {}

    def contours(key):
        if key not in cache:
            cache[key] = piece_contours(gs, key[0], key[1])
        return cache[key]

    init = {(l, hf): {v: contours(pieces_i[(l, hf, v)]) for v in range(NV) if (l, hf, v) in pieces_i}
            for l in range(len(L_CHARS)) for hf in (0, 1)}
    fin = {(l, t): {v: contours(pieces_f[(l, t, v)]) for v in range(NV) if (l, t, v) in pieces_f}
           for l in FINAL_INITIALS for t in range(1, len(T_CHARS))}
    return ids_i, ids_f, gids_i, gids_f, init, fin


# ---------------------------------------------------------------- 지표
def pair_metrics(pieces, box):
    """pieces: {모음: contours}. 반환 (NV,NV,3) 배열(없는 쌍 NaN)과 (NV,4) 정규화 bbox."""
    side = box[2]
    out = np.full((NV, NV, 3), np.nan, dtype=np.float32)
    bb = np.full((NV, 4), np.nan, dtype=np.float32)
    vs = [v for v, c in pieces.items() if c and any(len(k) >= 3 for k in c)]
    masks = {v: raster(pieces[v], box) for v in vs}
    vs = [v for v in vs if masks[v].any()]
    boxes = {v: bbox_of(pieces[v]) for v in vs}
    for v in vs:
        b = boxes[v]
        bb[v] = [(b[0] - box[0]) / side, (b[1] - box[1]) / side, (b[2] - box[0]) / side, (b[3] - box[1]) / side]
    for a, b in combinations(vs, 2):
        f_in = score(masks[a], masks[b])
        f_fit = 0.5 * (score(raster(fit(pieces[a], pieces[b]), box), masks[b])
                       + score(raster(fit(pieces[b], pieces[a]), box), masks[a]))
        dist = float(np.mean(np.abs(np.array(boxes[a]) - np.array(boxes[b])))) / side
        out[a, b] = out[b, a] = (f_in, f_fit, dist)
    for v in vs:
        out[v, v] = (1.0, 1.0, 0.0)
    return out, bb


def safe_box(font):
    """compound_finals.hangul_box는 이미 디코딩된 글리프(.data 없음)에서 실패하는 폰트가 있어 대체 경로를 둔다."""
    try:
        return hangul_box(font)
    except AttributeError:
        glyf, cmap = font["glyf"], font.getBestCmap()
        bs = []
        for cp in range(0xAC00, 0xD7A4, 7):
            if cp in cmap:
                g = glyf[cmap[cp]]
                if g.numberOfContours != 0:
                    g.recalcBounds(glyf)
                    bs.append((g.xMin, g.yMin, g.xMax, g.yMax))
        x0, y0 = min(b[0] for b in bs), min(b[1] for b in bs)
        return x0, y0, max(max(b[2] for b in bs) - x0, max(b[3] for b in bs) - y0)


def measure_grid(groups, box):
    """groups: {키: {모음: contours}} → (키 리스트, 지표 (K,NV,NV,3), bbox (K,NV,4))."""
    keys = list(groups)
    m = np.full((len(keys), NV, NV, 3), np.nan, dtype=np.float32)
    b = np.full((len(keys), NV, 4), np.nan, dtype=np.float32)
    for i, k in enumerate(keys):
        m[i], b[i] = pair_metrics(groups[k], box)
    return keys, m, b


# ---------------------------------------------------------------- 윤곽 근사 층
def outline_measure(font, box):
    upm = font["head"].unitsPerEm
    cmap = font.getBestCmap()
    init_fn, _ = initial_extractor(font, upm)
    fin_fn, _ = final_extractor(font, upm)
    init = {}
    for l in range(len(L_CHARS)):
        if l == REFERENCE_INITIAL:
            continue
        for hf in (0, 1):
            d = {}
            for v in range(NV):
                for t in ([0] if not hf else [T_CHARS.index(c) for c in HF_FINALS]):
                    ch, ref = syllable(l, V_CHARS[v], T_CHARS[t]), syllable(REFERENCE_INITIAL, V_CHARS[v], T_CHARS[t])
                    if ord(ch) not in cmap or ord(ref) not in cmap:
                        continue
                    try:
                        c = init_fn(ch, ref)
                    except ZeroDivisionError:
                        c = None
                    if c is not None:
                        d[v] = c
                        break
            init[(l, hf)] = d
    fin = {}
    for l in FINAL_INITIALS:
        for t in FINAL_IDX:
            d = {}
            for v in range(NV):
                ch, ref = syllable(l, V_CHARS[v], T_CHARS[t]), syllable(l, V_CHARS[v], "ㅇ")
                if ord(ch) not in cmap or ord(ref) not in cmap:
                    continue
                try:
                    c = fin_fn(ch, ref)
                except ZeroDivisionError:
                    c = None
                if c is not None:
                    d[v] = c
            fin[(l, t)] = d
    return init, fin


# ---------------------------------------------------------------- 폰트 하나
def measure_font(spec, cache_dir, force=False):
    path_out = os.path.join(cache_dir, spec["id"] + ".pkl")
    if os.path.exists(path_out) and not force:
        return pickle.load(open(path_out, "rb"))
    t0 = time.time()
    res = dict(spec=spec, status="ok", tier=None)
    try:
        font = TTFont(spec["path"])
        if "glyf" not in font:
            res["status"] = "no_glyf(CFF 등)"
            raise StopIteration
        gs = font.getGlyphSet()
        box = safe_box(font)
        res["composite_ratio"] = is_composite_font(font, gs)
        if res["composite_ratio"] >= 0.8:
            res["tier"] = "E"
            ids_i, ids_f, gids_i, gids_f, init, fin = exact_measure(font, gs, box)
            res.update(ids_i=ids_i, ids_f=ids_f, gids_i=gids_i, gids_f=gids_f)
        else:
            res["tier"] = "O"
            init, fin = outline_measure(font, box)
        res["init_keys"], res["init_m"], res["init_bb"] = measure_grid(init, box)
        res["fin_keys"], res["fin_m"], res["fin_bb"] = measure_grid(fin, box)
        if res["tier"] == "E":
            # 정확 층 폰트는 같은 방식의 윤곽 근사도 돌려 근사 층이 정확 층을 얼마나 닮는지 검증한다.
            oi, of = outline_measure(font, box)
            res["o_init_keys"], res["o_init_m"], res["o_init_bb"] = measure_grid(oi, box)
            res["o_fin_keys"], res["o_fin_m"], res["o_fin_bb"] = measure_grid(of, box)
    except StopIteration:
        pass
    except Exception:
        res["status"] = "error: " + traceback.format_exc(limit=2).replace("\n", " | ")[-300:]
    res["seconds"] = time.time() - t0
    pickle.dump(res, open(path_out, "wb"))
    return res


def _work(args):
    return measure_font(*args)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=os.path.join(os.environ.get("TMPDIR", "/tmp"), "vg_cache"))
    ap.add_argument("--only", default="", help="폰트 id에 포함된 문자열(쉼표 구분)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=9)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.cache, exist_ok=True)
    specs = font_list()
    # 11,172자(≥11100) 폰트만. 정확 층 후보는 커버리지가 낮아도 composite 검사로 걸러 쓰지 않는다(전부 11,172자 근처).
    specs = [s for s in specs if s["renderable"] >= MIN_RENDERABLE]
    if a.only:
        keys = a.only.split(",")
        specs = [s for s in specs if any(k in s["id"] for k in keys)]
    if a.limit:
        specs = specs[:a.limit]
    print(f"{len(specs)}개 폰트, 캐시 {a.cache}", flush=True)
    t0 = time.time()
    with Pool(a.jobs) as pool:
        for i, r in enumerate(pool.imap_unordered(_work, [(s, a.cache, a.force) for s in specs]), 1):
            print(f"[{i}/{len(specs)}] {r['spec']['id']} {r['tier']} {r['status'][:40]} {r.get('seconds', 0):.0f}s "
                  f"(누적 {time.time() - t0:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
