# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools", "pillow", "numpy", "scipy", "matplotlib"]
# ///
"""
모음 묶음 실험 2단계 — vg_measure.py가 만든 캐시(pkl)를 읽어 모음 21개의 초성·종성 조각 재사용 묶음을 정한다.

실행: uv run vg_analyze.py --cache DIR [--out output]
  출력: output/vowel_groups_report.txt, vowel_groups_heatmap.png, vowel_groups_curve.png, vowel_groups_examples.png

용어(모두 자모 이름 그대로): 슬롯 종류 = 초성 민글자(nf) / 초성 받침글자(hf) / 종성(fin).
오차 = 1 - 제자리 F1(지표 0, 앱이 오프셋 0으로 조각을 재사용할 때 실제로 겪는 오차). 지표 1(모양), 2(bbox 거리)는 보조.
폰트마다 (칸 = 자음)에 대해 모음 쌍 오차를 평균 → 폰트 행렬 → 폰트 중앙값이 종합 행렬(D).
군집: D의 평균연결 계층군집. 후보 묶음은 (a) 군집 k개, (b) 현재 앱 방식, (c) 사용자 손그림 후보.
"""
import argparse
import warnings
import glob
import os
import pickle
import sys
from collections import Counter, defaultdict
from itertools import combinations

import numpy as np
from scipy.cluster.hierarchy import fcluster, leaves_list, linkage
from scipy.spatial.distance import squareform

warnings.filterwarnings("ignore", category=RuntimeWarning)
HERE = os.path.dirname(os.path.abspath(__file__))
V = list("ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ")
NV = 21
L = list("ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ")
KINDS = ["nf", "hf", "fin"]
KIND_NAME = {"nf": "초성 민글자", "hf": "초성 받침글자", "fin": "종성"}
MIN_KEYS = 4  # 폰트가 한 슬롯 종류에서 이 수보다 적은 칸만 갖고 있으면 그 종류에서 뺀다


def vi(chars):
    return [V.index(c) for c in chars]


# 현재 앱: 초성 = 세로형 vs 가로+섞임 (jamo.rs InitialGroup), 종성 = 세로/가로/섞임 3배치 (vowel_layout)
VERT = "ㅏㅐㅑㅒㅓㅔㅕㅖㅣ"
HORI = "ㅗㅛㅜㅠㅡ"
MIXED = "ㅘㅙㅚㅝㅞㅟㅢ"
CURRENT_INIT = [vi(VERT), vi(HORI + MIXED)]
CURRENT_FIN = [vi(VERT), vi(HORI), vi(MIXED)]
# 사용자 손그림 후보(5묶음). 나머지 7개 모음(ㅣㅡㅢㅚㅝㅞㅟ)은 후보가 안 정함.
USER_CAND = ["ㅏㅑㅐㅒ", "ㅓㅕㅔㅖ", "ㅗㅛ", "ㅜㅠ", "ㅘㅙ"]
USER_LEFT = [c for c in V if c not in "".join(USER_CAND)]


def labels_from_groups(groups):
    lab = -np.ones(NV, dtype=int)
    for g, mem in enumerate(groups):
        for v in mem:
            lab[v] = g
    nxt = len(groups)
    for v in range(NV):  # 빠진 모음은 각자 1개짜리 묶음
        if lab[v] < 0:
            lab[v] = nxt
            nxt += 1
    return lab


def fmt_groups(lab):
    d = defaultdict(list)
    for v, g in enumerate(lab):
        d[g].append(V[v])
    return " | ".join("".join(m) for m in sorted(d.values(), key=lambda m: V.index(m[0])))


# ---------------------------------------------------------------- 로드
def load(cache):
    fonts = []
    st = Counter()
    for f in sorted(glob.glob(os.path.join(cache, "*.pkl"))):
        r = pickle.load(open(f, "rb"))
        st[(r["tier"], r["status"][:20])] += 1
        if r["status"] == "ok" and r["tier"]:
            fonts.append(r)
    return fonts, st


def slot_arrays(r, kind, exact=True):
    """(K,NV,NV,3) 지표 배열. exact=False면 정확 층 폰트의 윤곽 근사 쪽(o_*)."""
    pre = "" if (exact or r["tier"] != "E") else "o_"
    if kind == "fin":
        return r[pre + "fin_m"]
    keys, m = r[pre + "init_keys"], r[pre + "init_m"]
    hf = 1 if kind == "hf" else 0
    sel = [i for i, k in enumerate(keys) if k[1] == hf]
    return m[sel] if sel else m[:0]


def font_matrix(arr, metric):
    """칸 평균 (NV,NV) 오차/거리. metric 0,1은 1-F1, 2는 bbox 거리. 유효 칸 수가 MIN_KEYS 미만이면 None."""
    a = arr[..., metric]
    a = 1 - a if metric in (0, 1) else a
    ok = (~np.isnan(a)).sum(axis=0)
    with np.errstate(all="ignore"):
        m = np.nanmean(a, axis=0)
    # 대각(자기 자신)은 항상 0
    m[ok < MIN_KEYS] = np.nan
    if np.isnan(m).all() or (~np.isnan(a[:, 0, 0])).sum() < MIN_KEYS:
        return None
    return m


def aggregate(fonts, kind, metric, tier=None, exact=True, style=None):
    mats, ids = [], []
    for r in fonts:
        if tier and r["tier"] != tier:
            continue
        if style and r["spec"].get("maker") != style:
            continue
        m = font_matrix(slot_arrays(r, kind, exact), metric)
        if m is not None:
            mats.append(m)
            ids.append(r["spec"]["id"])
    if not mats:
        return None, [], []
    st = np.stack(mats)
    with np.errstate(all="ignore"):
        agg = np.nanmedian(st, axis=0)
    return agg, st, ids


def fill(D):
    D = D.copy()
    D[np.isnan(D)] = np.nanmean(D)
    D = (D + D.T) / 2
    np.fill_diagonal(D, 0)
    return D


def cluster(D, k=None, method="average"):
    Z = linkage(squareform(fill(D), checks=False), method)
    if k is None:
        return Z
    return fcluster(Z, k, "maxclust") - 1


def ari(a, b):
    a, b = np.asarray(a), np.asarray(b)
    n = len(a)
    ct = Counter(zip(a, b))
    c2 = lambda x: x * (x - 1) / 2
    s = sum(c2(v) for v in ct.values())
    sa = sum(c2(v) for v in Counter(a).values())
    sb = sum(c2(v) for v in Counter(b).values())
    exp = sa * sb / c2(n)
    mx = (sa + sb) / 2
    return 1.0 if mx == exp else (s - exp) / (mx - exp)


def pair_agree(a, b):
    """모음 쌍마다 (같은 묶음인가)가 두 묶음에서 일치하는 비율."""
    ok = tot = 0
    for i, j in combinations(range(NV), 2):
        ok += (a[i] == a[j]) == (b[i] == b[j])
        tot += 1
    return ok / tot


# ---------------------------------------------------------------- 묶음 평가
def eval_grouping(stack, lab):
    """폰트 행렬 스택(F,NV,NV) → 묶음 안/밖 오차의 폰트 중앙값·평균, 묶음별 안쪽 평균."""
    same = np.equal.outer(lab, lab) & ~np.eye(NV, dtype=bool)
    diff = ~np.equal.outer(lab, lab)
    iu = np.triu(np.ones((NV, NV), dtype=bool), 1)
    w, x = [], []
    for m in stack:
        a, b = m[same & iu], m[diff & iu]
        w.append(np.nanmean(a) if a.size and (~np.isnan(a)).any() else np.nan)
        x.append(np.nanmean(b) if b.size and (~np.isnan(b)).any() else np.nan)
    w, x = np.array(w), np.array(x)
    return dict(within_med=np.nanmedian(w), within_mean=np.nanmean(w), cross_med=np.nanmedian(x) if (~np.isnan(x)).any() else np.nan,
                within_p90=np.nanpercentile(w, 90) if (~np.isnan(w)).any() else np.nan, per_font=w)


def worst_pair_in_groups(D, lab):
    same = np.equal.outer(lab, lab) & ~np.eye(NV, dtype=bool)
    iu = np.triu(np.ones((NV, NV), dtype=bool), 1)
    vals = D[same & iu]
    return np.nanmax(vals) if vals.size else np.nan


# ---------------------------------------------------------------- 지정 k 선택
def choose_k(D, stack, cur_within):
    """현재 앱 방식의 안쪽 오차(중앙값)보다 나쁘지 않은 가장 작은 k. 없으면 None."""
    rows = []
    for k in range(2, NV + 1):
        lab = cluster(D, k)
        ev = eval_grouping(stack, lab)
        rows.append((k, lab, ev))
    pick = next((r for r in rows if r[2]["within_med"] <= cur_within), None)
    return rows, pick


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=os.path.join(os.environ.get("TMPDIR", "/tmp"), "vg_cache"))
    ap.add_argument("--out", default=os.path.join(HERE, "output"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    fonts, st = load(a.cache)
    out = []
    P = out.append
    P("# 모음 묶음 실험 보고서 (vg_analyze.py)")
    P(f"캐시 {a.cache}")
    P(f"폰트 상태: {dict(st)}")
    tiers = Counter(r["tier"] for r in fonts)
    P(f"분석에 쓴 폰트: 정확(E) {tiers['E']}, 윤곽 근사(O) {tiers['O']} (총 {len(fonts)})")
    P("제외: CFF 등 glyf 없음(측정 불가). 오류 상태 폰트 수: " + str(sum(v for (t, s), v in st.items() if s.startswith('error'))))
    P("정확 층 폰트: " + ", ".join(r["spec"]["id"] for r in fonts if r["tier"] == "E"))
    P("")
    res = {}
    for kind in KINDS:
        D0, S0, ids = aggregate(fonts, kind, 0)
        D1, S1, _ = aggregate(fonts, kind, 1)
        D2, S2, _ = aggregate(fonts, kind, 2)
        res[kind] = (D0, S0, ids, D1, D2)
    P("## 0. 데이터 규모")
    for kind in KINDS:
        D0, S0, ids, _, _ = res[kind]
        nE = sum(1 for i in ids if any(r["spec"]["id"] == i and r["tier"] == "E" for r in fonts))
        P(f"- {KIND_NAME[kind]}: 폰트 {len(ids)}개(E {nE}, O {len(ids) - nE}); 폰트마다 칸 수 중앙값 "
          f"{int(np.median([ (~np.isnan(slot_arrays(r, kind)[:, 0, 0, 0])).sum() for r in fonts if r['spec']['id'] in ids ]))}")
    P("")

    # ---------------- 1. 모음 쌍 오차 개요
    P("## 1. 모음 쌍 제자리 오차 (1-F1) 폰트 중앙값")
    pairs = [("ㅏ", "ㅐ"), ("ㅏ", "ㅑ"), ("ㅏ", "ㅓ"), ("ㅓ", "ㅔ"), ("ㅗ", "ㅛ"), ("ㅜ", "ㅠ"), ("ㅗ", "ㅜ"), ("ㅗ", "ㅘ"),
             ("ㅘ", "ㅙ"), ("ㅏ", "ㅘ"), ("ㅏ", "ㅗ"), ("ㅏ", "ㅣ"), ("ㅡ", "ㅗ"), ("ㅣ", "ㅢ"), ("ㅚ", "ㅗ"), ("ㅟ", "ㅜ"), ("ㅝ", "ㅜ"), ("ㅢ", "ㅡ")]
    P("쌍            " + "  ".join(f"{KIND_NAME[k]:>9}" for k in KINDS))
    for x, y in pairs:
        P(f"{x}-{y}          " + "  ".join(f"{res[k][0][V.index(x), V.index(y)]:>9.3f}" for k in KINDS))
    P("")

    # ---------------- 2. 묶음 후보 평가
    cur_lab = {"nf": labels_from_groups(CURRENT_INIT), "hf": labels_from_groups(CURRENT_INIT), "fin": labels_from_groups(CURRENT_FIN)}
    user_lab = labels_from_groups([vi(g) for g in USER_CAND])  # 나머지는 각자 단독
    # 사용자 후보에 나머지 7모음을 가장 가까운 묶음에 붙인 변형(초성 nf/hf/종성 각각 D 기준)
    P("## 2. 묶음 평가 (안쪽 오차 = 같은 묶음 모음 쌍의 1-F1, 폰트 중앙값. 바깥 = 다른 묶음 쌍)")
    chosen = {}
    curve = {}
    for kind in KINDS:
        D0, S0, ids, D1, D2 = res[kind]
        ev_cur = eval_grouping(S0, cur_lab[kind])
        rows, pick = choose_k(D0, S0, ev_cur["within_med"])
        curve[kind] = rows
        P(f"### {KIND_NAME[kind]}")
        P(f"현재 앱 묶음 [{fmt_groups(cur_lab[kind])}] ({len(set(cur_lab[kind]))}묶음): 안쪽 {ev_cur['within_med']:.3f} "
          f"(평균 {ev_cur['within_mean']:.3f}, p90 {ev_cur['within_p90']:.3f}) 바깥 {ev_cur['cross_med']:.3f}, 안쪽 최악 쌍 {worst_pair_in_groups(D0, cur_lab[kind]):.3f}")
        ev_u = eval_grouping(S0, user_lab)
        P(f"사용자 후보 5묶음 + 나머지 7모음 단독 = {len(set(user_lab))}묶음 [{fmt_groups(user_lab)}]: 안쪽 {ev_u['within_med']:.3f} "
          f"(평균 {ev_u['within_mean']:.3f}, p90 {ev_u['within_p90']:.3f}) 바깥 {ev_u['cross_med']:.3f}, 안쪽 최악 쌍 {worst_pair_in_groups(D0, user_lab):.3f}")
        # 나머지 7모음을 후보 묶음에 붙이기: 평균연결 거리가 가장 작은 묶음(단, 그 거리가 임계 이하일 때만)
        lab2 = user_lab.copy()
        assign = {}
        for v in vi(USER_LEFT):
            best = min(range(len(USER_CAND)), key=lambda g: np.nanmean([fill(D0)[v, u] for u in vi(USER_CAND[g])]))
            assign[V[v]] = (USER_CAND[best][0], float(np.nanmean([fill(D0)[v, u] for u in vi(USER_CAND[best])])))
            lab2[v] = best
        ev_u2 = eval_grouping(S0, lab2)
        P(f"사용자 후보 + 나머지를 가장 가까운 묶음에 붙임 [{fmt_groups(lab2)}] ({len(set(lab2))}묶음): 안쪽 {ev_u2['within_med']:.3f} "
          f"(p90 {ev_u2['within_p90']:.3f}), 안쪽 최악 쌍 {worst_pair_in_groups(D0, lab2):.3f}; 붙인 곳(대표모음, 평균거리): "
          + ", ".join(f"{k}→{v[0]}({v[1]:.2f})" for k, v in assign.items()))
        P("군집(평균연결) k별 안쪽/바깥 오차와 묶음:")
        for k, lab, ev in rows:
            if k in (2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14):
                P(f"  k={k:2d} 안쪽 {ev['within_med']:.3f} p90 {ev['within_p90']:.3f} 바깥 {ev['cross_med']:.3f} 최악쌍 {worst_pair_in_groups(D0, lab):.3f}  {fmt_groups(lab)}")
        chosen[kind] = pick
        P(f"현재 앱 안쪽 오차({ev_cur['within_med']:.3f}) 이하가 되는 가장 작은 군집 수: "
          + (f"k={pick[0]} [{fmt_groups(pick[1])}] 안쪽 {pick[2]['within_med']:.3f}" if pick else "없음"))
        P("")

    # ---------------- 2b. 초성 합동 (nf+hf 평균) 군집
    Dj = np.nanmean([res["nf"][0], res["hf"][0]], axis=0)
    Sj = []
    ids_common = [i for i in res["nf"][2] if i in res["hf"][2]]
    for i in ids_common:
        Sj.append(np.nanmean([res["nf"][1][res["nf"][2].index(i)], res["hf"][1][res["hf"][2].index(i)]], axis=0))
    Sj = np.stack(Sj)
    evc = eval_grouping(Sj, cur_lab["nf"])
    rowsj, pickj = choose_k(Dj, Sj, evc["within_med"])
    P("### 초성 합동(민글자·받침글자 평균) — 두 상황이 같은 묶음을 쓸 때")
    P(f"현재 앱 2묶음(세로 | 가로+섞임): 안쪽 {evc['within_med']:.3f} 바깥 {evc['cross_med']:.3f}")
    for k, lab, ev in rowsj:
        if k <= 10:
            P(f"  k={k:2d} 안쪽 {ev['within_med']:.3f} p90 {ev['within_p90']:.3f} 바깥 {ev['cross_med']:.3f}  {fmt_groups(lab)}")
    P("")

    # ---------------- 3. 안정성
    P("## 3. 안정성")
    P("### 3a. 폰트별 군집 vs 종합 군집 (조정 랜드 지수 ARI, 쌍 일치율; 폰트별 행렬 평균연결 k개)")
    stab = {}
    for kind in KINDS:
        D0, S0, ids, _, _ = res[kind]
        for k in (4, 6, 8):
            agg = cluster(D0, k)
            aris, pas = [], []
            for m in S0:
                if np.isnan(m).mean() > 0.4:
                    continue
                lab = cluster(m, k)
                aris.append(ari(agg, lab))
                pas.append(pair_agree(agg, lab))
            stab[(kind, k)] = (np.median(aris), np.percentile(aris, 25), np.median(pas), len(aris))
            P(f"  {KIND_NAME[kind]} k={k}: ARI 중앙값 {np.median(aris):.2f} (사분위 하한 {np.percentile(aris, 25):.2f}), 쌍 일치율 중앙값 {np.median(pas):.2f} (폰트 {len(aris)})")
    P("### 3b. 정확(E) vs 윤곽 근사(O) 종합 행렬 (각각 따로 군집)")
    for kind in KINDS:
        DE, SE, _ = aggregate(fonts, kind, 0, tier="E")
        DO, SO, _ = aggregate(fonts, kind, 0, tier="O")
        if DE is None or DO is None:
            continue
        iu = np.triu_indices(NV, 1)
        ok = ~np.isnan(DE[iu]) & ~np.isnan(DO[iu])
        cor = np.corrcoef(DE[iu][ok], DO[iu][ok])[0, 1]
        line = f"  {KIND_NAME[kind]}: 폰트 E {len(SE)} / O {len(SO)}, 모음 쌍 오차 상관 {cor:.2f}, 평균 오차 E {np.nanmean(DE[iu]):.3f} O {np.nanmean(DO[iu]):.3f}; "
        for k in (4, 6):
            line += f"k={k} ARI {ari(cluster(DE, k), cluster(DO, k)):.2f} 쌍일치 {pair_agree(cluster(DE, k), cluster(DO, k)):.2f}; "
        P(line)
    # E 폰트의 윤곽 근사(o_*)와 정확 지표 비교: 근사가 정확을 닮는가
    P("  정확 층 폰트에서 정확 지표(부품)와 같은 폰트의 윤곽 근사 지표 비교:")
    for kind in KINDS:
        DE, SE, _ = aggregate(fonts, kind, 0, tier="E", exact=True)
        DA, SA, _ = aggregate(fonts, kind, 0, tier="E", exact=False)
        if DE is None or DA is None:
            continue
        iu = np.triu_indices(NV, 1)
        ok = ~np.isnan(DE[iu]) & ~np.isnan(DA[iu])
        P(f"    {KIND_NAME[kind]}: 상관 {np.corrcoef(DE[iu][ok], DA[iu][ok])[0, 1]:.2f}, 평균 오차 정확 {np.nanmean(DE[iu]):.3f} 근사 {np.nanmean(DA[iu]):.3f}, k=4 ARI {ari(cluster(DE, 4), cluster(DA, 4)):.2f}")
    P("### 3c. 스타일별(제작자 maker; manifest style 열은 폰트마다 달라 못 씀) 종합 군집 vs 전체 (k=6)")
    styles = Counter(r["spec"].get("maker") for r in fonts)
    for kind in KINDS:
        D0 = res[kind][0]
        agg = cluster(D0, 6)
        parts = []
        for s, n in styles.most_common():
            if n < 8:
                continue
            Ds, Ss, _ = aggregate(fonts, kind, 0, style=s)
            if Ds is None:
                continue
            parts.append(f"{s}({len(Ss)}) ARI {ari(agg, cluster(Ds, 6)):.2f}")
        P(f"  {KIND_NAME[kind]}: " + "; ".join(parts))
    # 종합 행렬에서 가장 벗어난 폰트(폰트별 오차 행렬과 종합 행렬의 상관이 낮은 폰트)
    P("### 3d. 종합과 가장 안 맞는 폰트 (모음 쌍 오차 상관 하위 5, 초성 민글자 / 종성)")
    for kind in ("nf", "fin"):
        D0, S0, ids, _, _ = res[kind]
        iu = np.triu_indices(NV, 1)
        cs = []
        for m, i in zip(S0, ids):
            ok = ~np.isnan(m[iu]) & ~np.isnan(D0[iu])
            if ok.sum() > 50:
                cs.append((np.corrcoef(m[iu][ok], D0[iu][ok])[0, 1], i))
        cs.sort()
        P(f"  {KIND_NAME[kind]}: " + ", ".join(f"{i}({c:.2f})" for c, i in cs[:5]) + f"; 상관 중앙값 {np.median([c for c, _ in cs]):.2f}")
    # E 폰트의 설계자 재사용(부품 이름·오프셋 동일 여부)
    P("### 3e. 정확 층 폰트에서 디자이너가 실제로 같은 부품(글리프+오프셋)을 재사용한 모음 쌍 비율")
    Eout = {}
    for kind in KINDS:
        acc, accg = np.zeros((NV, NV)), np.zeros((NV, NV))
        cnt = np.zeros((NV, NV))
        nfont = 0
        for r in fonts:
            if r["tier"] != "E":
                continue
            if kind == "fin":
                I, G = r["ids_f"], r.get("gids_f", r["ids_f"])
                I = I.reshape(-1, NV)
                G = G.reshape(-1, NV)
            else:
                hf = 1 if kind == "hf" else 0
                I, G = r["ids_i"][:, hf, :], r.get("gids_i", r["ids_i"])[:, hf, :]
            nfont += 1
            for i_row, g_row in zip(I, G):
                for x in range(NV):
                    for y in range(NV):
                        if i_row[x] >= 0 and i_row[y] >= 0:
                            cnt[x, y] += 1
                            acc[x, y] += i_row[x] == i_row[y]
                            accg[x, y] += g_row[x] == g_row[y]
        with np.errstate(all="ignore"):
            Eout[kind] = (acc / cnt, accg / cnt)
    for kind in KINDS:
        R, Rg = Eout[kind]
        iu = np.triu_indices(NV, 1)
        P(f"  {KIND_NAME[kind]}: 평균 재사용률 {np.nanmean(R[iu]):.3f} (글리프 이름만 {np.nanmean(Rg[iu]):.3f}); "
          f"ㅏ-ㅐ {R[0, 1]:.2f}, ㅏ-ㅓ {R[0, 4]:.2f}, ㅗ-ㅛ {R[8, 12]:.2f}, ㅜ-ㅠ {R[13, 17]:.2f}, ㅗ-ㅜ {R[8, 13]:.2f}, ㅘ-ㅙ {R[9, 10]:.2f}, ㅏ-ㅗ {R[0, 8]:.2f}, ㅗ-ㅘ {R[8, 9]:.2f}")
    P("  같은 부품을 쓰는 모음의 군집(평균연결, 1-재사용률, k=4·6):")
    for kind in KINDS:
        R = Eout[kind][0]
        P(f"    {KIND_NAME[kind]}: k=4 {fmt_groups(cluster(1 - R, 4))}  /  k=6 {fmt_groups(cluster(1 - R, 6))}")
    P("")

    # ---------------- 4. 옛 결과와 대조
    P("## 4. 현재 4묶음 방식의 같은 묶음 vs 다른 묶음 오차 (옛 FINDINGS: Noto Sans KR 같은 묶음 12~19%, 다른 묶음 50~75%)")
    P("  주의: FINDINGS의 '가로모임/세로모임'은 모임꼴 용어(가로모임 = ㅏ형)라 앱의 묶음과 정반대 이름이다. 여기서는 모음 이름 그대로: 세로 = ㅏㅐㅑㅒㅓㅔㅕㅖㅣ, 가로+섞임 = 나머지.")
    for kind in ("nf", "hf"):
        D0, S0, ids, _, _ = res[kind]
        lab = cur_lab[kind]
        for tier in (None, "E", "O"):
            _, S, _ = aggregate(fonts, kind, 0, tier=tier)
            if S is None or len(S) == 0:
                continue
            e = eval_grouping(S, lab)
            P(f"  {KIND_NAME[kind]} 티어 {tier or '전체'}: 폰트 {len(S)}, 같은 묶음 오차 중앙값 {e['within_med']:.1%} (p90 {e['within_p90']:.1%}), 다른 묶음 {e['cross_med']:.1%}, 비 {e['cross_med'] / e['within_med']:.1f}배")
    for name in ("exp__NotoSansKR-Static400", "exp__NotoSansKR-Regular"):
        for r in fonts:
            if r["spec"]["id"] == name:
                for kind in ("nf", "hf"):
                    m = font_matrix(slot_arrays(r, kind), 0)
                    if m is None:
                        continue
                    e = eval_grouping(m[None], cur_lab[kind])
                    P(f"  {name} {KIND_NAME[kind]}: 같은 묶음 {e['within_med']:.1%}, 다른 묶음 {e['cross_med']:.1%}")
    D0, S0, _, _, _ = res["fin"]
    for tier in (None, "E", "O"):
        _, S, _ = aggregate(fonts, "fin", 0, tier=tier)
        e = eval_grouping(S, cur_lab["fin"])
        P(f"  종성(3배치) 티어 {tier or '전체'}: 같은 묶음 {e['within_med']:.1%}, 다른 묶음 {e['cross_med']:.1%}")
    P("")

    # ---------------- 5. 권고
    P("## 5. 요약 표: 묶음 수와 슬롯 수")
    P("슬롯 수 = 묶음 수 x 자음 수. 초성은 (민글자·받침글자) 2상황 x 19자음, 종성은 27자음(ㅇ 포함, 겹받침 제외).")
    P("  방식                 초성 민 | 초성 받침 | 종성  (묶음 수)")

    def ev_row(name, labs):
        cells = []
        for kind in KINDS:
            ev = eval_grouping(res[kind][1], labs[kind])
            cells.append(f"{len(set(labs[kind]))}묶음 안쪽 {ev['within_med']:.3f}")
        P(f"  {name:20s} " + " | ".join(cells))
    ev_row("현재 앱", cur_lab)
    ev_row("사용자 후보(나머지 단독)", {k: user_lab for k in KINDS})
    for kk in (4, 5, 6, 7, 8):
        ev_row(f"군집 k={kk}", {kind: cluster(res[kind][0], kk) for kind in KINDS})
    P("")

    # ---------------- 6. 이름 붙인 권고 묶음
    P("## 6. 이름 붙인 묶음 평가 (전체 / 정확 E / 윤곽 O 폰트 중앙값; 묶음별 안쪽 평균; 슬롯 수)")
    NAMED_INIT = {
        "현재 앱(2)": CURRENT_INIT,
        "R5 세로|ㅗㅛ|ㅜㅠㅡ|ㅘㅙㅚㅢ|ㅝㅞㅟ": [vi(VERT), vi("ㅗㅛ"), vi("ㅜㅠㅡ"), vi("ㅘㅙㅚㅢ"), vi("ㅝㅞㅟ")],
        "R6 R5에서 ㅡ 분리": [vi(VERT), vi("ㅗㅛ"), vi("ㅜㅠ"), vi("ㅡ"), vi("ㅘㅙㅚㅢ"), vi("ㅝㅞㅟ")],
        "R6b ㅡ를 ㅗㅛ와": [vi(VERT), vi("ㅗㅛㅡ"), vi("ㅜㅠ"), vi("ㅘㅙㅚㅢ"), vi("ㅝㅞㅟ")],
        "U7 사용자안+ㅣ→ㅏ,ㅚㅢ→ㅘ,ㅝㅞㅟ,ㅡ": [vi("ㅏㅐㅑㅒㅣ"), vi("ㅓㅔㅕㅖ"), vi("ㅗㅛ"), vi("ㅜㅠ"), vi("ㅘㅙㅚㅢ"), vi("ㅝㅞㅟ"), vi("ㅡ")],
        "사용자안 5묶음만(나머지 단독 7)": [vi(g) for g in USER_CAND],
    }
    NAMED_FIN = {
        "현재 앱(3배치)": CURRENT_FIN,
        "F4 세로|ㅗㅛㅜㅠㅡ|ㅘㅙㅚㅢ|ㅝㅞㅟ": [vi(VERT), vi("ㅗㅛㅜㅠㅡ"), vi("ㅘㅙㅚㅢ"), vi("ㅝㅞㅟ")],
        "F6 ㅏㅑㅓㅕㅣ|ㅐㅒㅔㅖ|ㅗㅛㅜㅠㅡ|ㅘㅚㅢ|ㅙㅝㅟ|ㅞ": [vi("ㅏㅑㅓㅕㅣ"), vi("ㅐㅒㅔㅖ"), vi("ㅗㅛㅜㅠㅡ"), vi("ㅘㅚㅢ"), vi("ㅙㅝㅟ"), vi("ㅞ")],
        "F5 세로|ㅗㅛㅜㅠㅡ|ㅘㅙㅚㅢ|ㅝㅟ|ㅞ": [vi(VERT), vi("ㅗㅛㅜㅠㅡ"), vi("ㅘㅙㅚㅢ"), vi("ㅝㅟ"), vi("ㅞ")],
        "U7 (초성과 같은 사용자안 변형)": NAMED_INIT["U7 사용자안+ㅣ→ㅏ,ㅚㅢ→ㅘ,ㅝㅞㅟ,ㅡ"],
    }
    for kind in KINDS:
        named = NAMED_FIN if kind == "fin" else NAMED_INIT
        n_cons = 27 if kind == "fin" else 19
        mult = 1 if kind == "fin" else 2
        P(f"### {KIND_NAME[kind]}")
        for name, gr in named.items():
            lab = labels_from_groups(gr)
            ng = len(set(lab))
            row = f"  {name}: {ng}묶음 슬롯 {ng * n_cons}" + ("(민글자+받침글자 합 " + str(ng * n_cons * 2) + ")" if kind != "fin" else "")
            for tier in (None, "E", "O"):
                _, S, _ = aggregate(fonts, kind, 0, tier=tier)
                e = eval_grouping(S, lab)
                row += f" | {tier or '전체'} {e['within_med']:.3f}(p90 {e['within_p90']:.3f})"
            P(row)
            D0 = res[kind][0]
            parts = []
            for g in sorted(set(lab)):
                mem = [v for v in range(NV) if lab[v] == g]
                if len(mem) > 1:
                    vals = [D0[x, y] for x, y in combinations(mem, 2)]
                    parts.append("".join(V[v] for v in mem) + f" {np.nanmean(vals):.3f}/최악{np.nanmax(vals):.3f}")
            P("     묶음별 평균/최악쌍: " + "; ".join(parts))
    P("")
    P("### 지표 1(bbox 맞춤 뒤 모양 차이)·지표 2(bbox 거리) 종합 — 모음 쌍 몇 개")
    for kind in KINDS:
        D1, D2 = res[kind][3], res[kind][4]
        P(f"  {KIND_NAME[kind]} (모양 오차 / bbox거리[칸]): " + ", ".join(
            f"{x}-{y} {D1[V.index(x), V.index(y)]:.2f}/{D2[V.index(x), V.index(y)]:.3f}" for x, y in [("ㅏ", "ㅓ"), ("ㅏ", "ㅐ"), ("ㅗ", "ㅜ"), ("ㅗ", "ㅘ"), ("ㅏ", "ㅗ"), ("ㅡ", "ㅜ"), ("ㅡ", "ㅗ"), ("ㅘ", "ㅝ"), ("ㅘ", "ㅚ"), ("ㅝ", "ㅟ")]))
    P("")
    with open(os.path.join(a.out, "vowel_groups_report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print("\n".join(out))
    plots(a.out, res, curve, cur_lab, user_lab, fonts, Eout)


# ---------------------------------------------------------------- PNG
def setup_font():
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import font_manager as fm
    cands = ["AppleGothic", "Apple SD Gothic Neo", "NanumGothic", "Noto Sans CJK KR"]
    have = {f.name for f in fm.fontManager.ttflist}
    for c in cands:
        if c in have:
            matplotlib.rcParams["font.family"] = c
            return
    print("경고: 한글 글꼴을 못 찾음", file=sys.stderr)


def plots(out, res, curve, cur_lab, user_lab, fonts, Eout):
    import matplotlib.pyplot as plt
    setup_font()
    # 1) 히트맵 (군집 순서)
    fig, axes = plt.subplots(2, 3, figsize=(20, 13))
    for ax, kind in zip(axes[0], KINDS):
        D0 = fill(res[kind][0])
        order = leaves_list(cluster(res[kind][0]))
        im = ax.imshow(D0[np.ix_(order, order)], cmap="viridis_r", vmin=0, vmax=0.7)
        ax.set_xticks(range(NV))
        ax.set_yticks(range(NV))
        ax.set_xticklabels([V[i] for i in order], fontsize=11)
        ax.set_yticklabels([V[i] for i in order], fontsize=11)
        ax.set_title(f"{KIND_NAME[kind]} 제자리 오차(1-F1) 폰트 중앙값 (n={len(res[kind][1])})")
        plt.colorbar(im, ax=ax, fraction=0.046)
    for ax, kind in zip(axes[1], KINDS):
        R = Eout[kind][0]
        R = np.where(np.isnan(R), 0, R)
        order = leaves_list(cluster(1 - R))
        im = ax.imshow(R[np.ix_(order, order)], cmap="magma_r", vmin=0, vmax=1)
        ax.set_xticks(range(NV))
        ax.set_yticks(range(NV))
        ax.set_xticklabels([V[i] for i in order], fontsize=11)
        ax.set_yticklabels([V[i] for i in order], fontsize=11)
        ax.set_title(f"{KIND_NAME[kind]} 정확 층 디자이너 재사용률(같은 부품·오프셋)")
        plt.colorbar(im, ax=ax, fraction=0.046)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "vowel_groups_heatmap.png"), dpi=90)
    plt.close(fig)
    # 2) 묶음 수 vs 안쪽 오차
    fig, axes = plt.subplots(1, 3, figsize=(17, 5))
    for ax, kind in zip(axes, KINDS):
        ks = [r[0] for r in curve[kind]]
        ax.plot(ks, [r[2]["within_med"] for r in curve[kind]], "o-", label="군집: 안쪽 중앙값")
        ax.plot(ks, [r[2]["within_p90"] for r in curve[kind]], "s--", label="군집: 안쪽 p90")
        ev = eval_grouping(res[kind][1], cur_lab[kind])
        ax.scatter([len(set(cur_lab[kind]))], [ev["within_med"]], c="r", s=90, marker="*", label="현재 앱", zorder=5)
        ev = eval_grouping(res[kind][1], user_lab)
        ax.scatter([len(set(user_lab))], [ev["within_med"]], c="g", s=90, marker="D", label="사용자 후보(+단독 7)", zorder=5)
        ax.set_xlabel("묶음 수")
        ax.set_ylabel("같은 묶음 모음 쌍의 1-F1")
        ax.set_title(KIND_NAME[kind])
        ax.grid(alpha=.3)
        ax.legend()
    fig.tight_layout()
    fig.savefig(os.path.join(out, "vowel_groups_curve.png"), dpi=90)
    plt.close(fig)
    examples(out, fonts, res)


def examples(out, fonts, res):
    """자음 ㄱ ㅅ ㅁ의 초성 조각을 모음별로 제자리에 겹쳐 그린다. 정확 층 1개·윤곽 근사 1개."""
    import matplotlib.pyplot as plt
    sys.path.insert(0, HERE)
    import vg_measure as vm
    from fontTools.ttLib import TTFont
    from initial_groups import extractor as init_ex
    Es = [r for r in fonts if r["tier"] == "E"]
    Os = [r for r in fonts if r["tier"] == "O" and r["spec"]["id"].startswith(("exp__Gowun", "exp__Jua"))] or [r for r in fonts if r["tier"] == "O"]
    picks = []
    if Es:
        picks.append(Es[0])
    if Os:
        picks.append(Os[0])
    colors = {"세로(ㅏㅐㅑㅒㅓㅔㅕㅖㅣ)": ("tab:blue", VERT), "가로(ㅗㅛㅜㅠㅡ)": ("tab:red", HORI), "섞임(ㅘㅙㅚㅝㅞㅟㅢ)": ("tab:green", MIXED)}
    cons = [("ㄱ", 0), ("ㅅ", 9), ("ㅁ", 6)]
    fig, axes = plt.subplots(len(picks) * 2, len(cons), figsize=(5 * len(cons), 5 * len(picks) * 2))
    axes = np.atleast_2d(axes)
    for pi, r in enumerate(picks):
        font = TTFont(r["spec"]["path"])
        gs = font.getGlyphSet()
        box = vm.safe_box(font)
        upm = font["head"].unitsPerEm
        if r["tier"] == "O":
            fn, _ = init_ex(font, upm)
        for hf in (0, 1):
            for ci, (cch, l) in enumerate(cons):
                ax = axes[pi * 2 + hf, ci]
                for name, (col, mem) in colors.items():
                    for vch in mem:
                        v = V.index(vch)
                        try:
                            if r["tier"] == "E":
                                p = None
                                for t in ([0] if not hf else [vm.T_CHARS.index(c) for c in vm.HF_FINALS]):
                                    parts = vm.composite_parts(font, gs, vm.syllable(l, vch, vm.T_CHARS[t]))
                                    if parts and len(parts) == (2 if t == 0 else 3):
                                        p = parts[0]
                                        break
                                cs = vm.piece_contours(gs, p[0], p[1]) if p else None
                            else:
                                cs = None
                                for t in ([0] if not hf else [vm.T_CHARS.index(c) for c in vm.HF_FINALS]):
                                    ch, ref = vm.syllable(l, vch, vm.T_CHARS[t]), vm.syllable(vm.REFERENCE_INITIAL, vch, vm.T_CHARS[t])
                                    cs = fn(ch, ref)
                                    if cs is not None:
                                        break
                        except Exception:
                            cs = None
                        for c in cs or []:
                            a = np.array(c)
                            ax.fill((a[:, 0] - box[0]) / box[2], (a[:, 1] - box[1]) / box[2], color=col, alpha=0.10, lw=0)
                            ax.plot((a[:, 0] - box[0]) / box[2], (a[:, 1] - box[1]) / box[2], color=col, alpha=0.35, lw=0.6)
                ax.set_xlim(0, 1)
                ax.set_ylim(0, 1)
                ax.set_aspect("equal")
                ax.set_title(f"{r['spec']['id'][:26]} ({r['tier']}) 초성 {cch} {'받침글자' if hf else '민글자'}", fontsize=9)
    from matplotlib.lines import Line2D
    fig.legend([Line2D([0], [0], color=c[0], lw=3) for c in colors.values()], list(colors), loc="lower center", ncol=3)
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(os.path.join(out, "vowel_groups_examples.png"), dpi=70)
    plt.close(fig)


if __name__ == "__main__":
    main()
