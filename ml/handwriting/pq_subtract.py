"""기준선: 같은 폰트의 참조 음절에서 모음·받침 잉크를 빼서 붙은 초성만 남긴다(학습 없음).

붙은 음절 S(초성 C, 모음 V, 받침 T)는 초성 조각이 모음과 한 덩어리라 slot_split이 통째로 버린다.
같은 폰트에서 초성이 ㅇ인 참조 음절 R(ㅇ, V, T)은 모음·받침이 S와 같은 자리에 같은 모양으로 있다(ㅇ만 다르다).
R에서 초성 구역의 잉크(ㅇ 고리)를 빼면 「모음+받침 잉크」가 되고, 이것을 S에서 빼면 초성만 남는다.

  vt   = R의 잉크 중 초성 구역 밖 잉크 (픽셀 단위 구역 자르기, ㅇ 고리는 초성 구역 안에 있다)
  init = S의 잉크 − 팽창(vt, d)  →  작은 부스러기 제거  →  초성 구역에 걸친 덩어리만 남김

시험 A(정답 있음): 부품 참조(composite) 폰트의 실제 렌더에서 「붙은」 초성만 골라 정답 부품과의 F1을 재고, 지금 규칙
(slot_split.split의 덩어리 배정)과 비교한다. 정답은 overlap_f1(폰트가 실제로 쓴 부품)이고 방법은 정답을 보지 않는다.

시험 B(AI 이미지): 같은 폰트의 참고 36자로 대상 음절 S와 참조 음절 R(초성 ㅇ)을 앱과 같은 방식(dm.generate)으로 함께 생성한다.
정답은 폰트가 실제로 쓴 초성 부품(overlap_f1). AI가 음절마다 따로 그려 모음이 미세하게 다르므로 실제 폰트 렌더보다 어렵다.
참고 36자가 초성·모음 자모를 다 덮지는 않으므로(앱과 같다) 그 자모가 필요한 음절도 생성된다.

실행: python ml/handwriting/pq_subtract.py exact [--fonts 8] [--per-font 150]
      python ml/handwriting/pq_subtract.py ai [--fonts 8] [--per-font 150]
"""
import argparse
import collections
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
from fontTools.ttLib import TTFont
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "experiments/composition-level"))
import data_e1 as e1  # noqa: E402
import slot_split as ss  # noqa: E402
from vg_measure import composite_parts  # noqa: E402

FONTS = ROOT / "datasets/handwriting_fonts/ttf"
OUT = ROOT / "ml/runs/piece_quality/subtract"
V = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
L = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
T = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"
IEUNG = L.index("ㅇ")
HARD_V = set("ㅗㅛㅘㅙㅚㅢㅜㅠㅝㅞㅟㅡ")  # 초성이 모음 위에 올라 붙기 쉬운 모음(가로 모음 계열)
DILATE = 1
MIN_KEEP = 8
VARIANTS = {"팽창0": {"dilate": 0}, "보호": {"protect": True}, "팽창0+보호": {"dilate": 0, "protect": True},
            "팽창2": {"dilate": 2}}


def syl(cho: int, jung: int, jong: int) -> str:
    return chr(0xAC00 + cho * 588 + jung * 28 + jong)


def subtract_piece(s_img: np.ndarray, r_img: np.ndarray, regions_s, regions_r, dilate: int = DILATE,
                   protect: bool = False) -> np.ndarray | None:
    """S에서 R의 모음·받침 잉크를 빼고 초성 구역에 걸친 덩어리만 남긴다. 정답을 쓰지 않는다.

    dilate  빼는 잉크를 몇 픽셀 불릴지(0이면 그대로). 불리면 위치 어긋남에 강하지만 초성 획도 깎인다.
    protect True이면 S의 초성 구역 안에서는 빼지 않는다(초성 획이 모음 획과 겹치는 곳이 지워지는 것을 막는다).
    """
    ms, mr = ss.role_masks(*regions_s, s_img), ss.role_masks(*regions_r, r_img)
    if ms is None or mr is None:
        return None
    r_ink = r_img < ss.INK
    vt = r_ink & ~mr[0]  # 참조에서 초성 구역 밖 잉크 = 모음+받침
    if dilate:
        vt = ndimage.binary_dilation(vt, iterations=dilate)
    if protect:
        vt = vt & ~ms[0]
    resid = (s_img < ss.INK) & ~vt
    lab, n = ndimage.label(resid, structure=np.ones((3, 3)))
    keep = np.zeros_like(resid)
    for k in range(1, n + 1):
        comp = lab == k
        if comp.sum() >= MIN_KEEP and (comp & ms[0]).sum() / comp.sum() >= 0.5:
            keep |= comp
    return keep if keep.any() else None


def is_touching(img: np.ndarray, masks: list) -> bool:
    """초성이 다른 자모와 한 덩어리로 붙었는가: 초성 구역에 15% 넘게 걸친 덩어리 중 초성 비율이 85% 미만인 것이 있다."""
    ink = img < ss.INK
    lab, n = ndimage.label(ink, structure=np.ones((3, 3)))
    sizes = ndimage.sum(ink, lab, range(1, n + 1))
    comps = [lab == k + 1 for k in range(n) if sizes[k] >= ss.MIN_PIXELS]
    fr = [(c & masks[0]).sum() / c.sum() for c in comps]
    touch = [f for f in fr if f >= ss.TOUCH]
    return bool(touch) and not all(f >= ss.PURE for f in touch)


def exact_test(font_id: str, per_font: int, rng: random.Random) -> dict:
    path = FONTS / f"{font_id.replace('/', '__')}.ttf"
    ft = TTFont(str(path))
    gs = ft.getGlyphSet()
    chars = [syl(c, v, t) for c in range(19) for v in range(21) for t in range(28) if V[v] in HARD_V and c != IEUNG]
    rng.shuffle(chars)
    pool = chars[: per_font * 6]
    need = set(pool)
    for ch in pool:  # 참조 음절: 같은 모음·받침, 초성 ㅇ
        code = ord(ch) - 0xAC00
        need.add(syl(IEUNG, code % 588 // 28, code % 28))
    imgs = ss.dm.render(ss.subset_ttf(path, "".join(sorted(need))))
    regions = ss.noto_regions(sorted(need))
    rows = []
    for ch in pool:
        if len(rows) >= per_font:
            break
        if ch not in imgs or ch not in regions:
            continue
        code = ord(ch) - 0xAC00
        cho, jung, jong = code // 588, code % 588 // 28, code % 28
        ref = syl(IEUNG, jung, jong)
        if ref not in imgs or ref not in regions:
            continue
        if not hasattr(imgs[ch], "size") or not hasattr(imgs[ref], "size"):
            continue
        s_img, r_img = np.asarray(imgs[ch], np.uint8), np.asarray(imgs[ref], np.uint8)
        ms = ss.role_masks(*regions[ch], s_img)
        parts = composite_parts(ft, gs, ch)
        if ms is None or not parts:
            continue
        if not is_touching(s_img, ms):  # 붙은 초성만 시험한다
            continue
        clean, pieces = ss.split(s_img, ms)
        base_piece = pieces[0]
        got = subtract_piece(s_img, r_img, regions[ch], regions[ref])
        f_rule = e1.overlap_f1(gs, parts, 0, base_piece, s_img) if base_piece.any() else 0.0
        f_sub = e1.overlap_f1(gs, parts, 0, got, s_img) if got is not None else 0.0
        rows.append({"font": font_id, "char": ch, "vowel": V[jung], "final": jong > 0, "cho": L[cho],
                     "f1_rule": f_rule or 0.0, "f1_sub": f_sub or 0.0, "sub_none": got is None})
    return {"font": font_id, "rows": rows}


def ai_test(font_id: str, per_font: int, rng: random.Random, gen, refs_chars: list) -> dict:
    path = FONTS / f"{font_id.replace('/', '__')}.ttf"
    ft = TTFont(str(path))
    gs = ft.getGlyphSet()
    written = {c: im for c, im in ss.dm.render(ss.subset_ttf(path, "".join(refs_chars))).items() if hasattr(im, "size")}
    chars = [syl(c, v, t) for c in range(19) for v in range(21) for t in range(1, 28) if V[v] in HARD_V and c != IEUNG]
    rng.shuffle(chars)
    targets, refs_needed = [], set()
    for ch in chars:  # 폰트가 부품 글리프로 가진 글자만(정답 필요). 참조 음절도 생성 가능해야 한다.
        if ch in refs_chars or not composite_parts(ft, gs, ch):
            continue
        code = ord(ch) - 0xAC00
        ref = syl(IEUNG, code % 588 // 28, code % 28)
        targets.append(ch)
        refs_needed.add(ref)
        if len(targets) >= per_font * 2:
            break
    todo = sorted(set(targets) | refs_needed)
    out = ss.dm.generate(gen, written, todo, batch=128)
    regions = ss.noto_regions(todo)
    rows = []
    for ch in targets:
        if len(rows) >= per_font:
            break
        code = ord(ch) - 0xAC00
        cho, jung, jong = code // 588, code % 588 // 28, code % 28
        ref = syl(IEUNG, jung, jong)
        if ch not in regions or ref not in regions or not hasattr(out.get(ch), "size") or not hasattr(out.get(ref), "size"):
            continue
        s_img, r_img = np.asarray(out[ch], np.uint8), np.asarray(out[ref], np.uint8)
        ms = ss.role_masks(*regions[ch], s_img)
        if ms is None or not is_touching(s_img, ms):
            continue
        clean, pieces = ss.split(s_img, ms)
        parts = composite_parts(ft, gs, ch)
        got = subtract_piece(s_img, r_img, regions[ch], regions[ref])
        f_rule = e1.overlap_f1(gs, parts, 0, pieces[0], s_img) if pieces[0].any() else 0.0
        f_sub = e1.overlap_f1(gs, parts, 0, got, s_img) if got is not None else 0.0
        variants = {}
        for name, kw in VARIANTS.items():
            g = subtract_piece(s_img, r_img, regions[ch], regions[ref], **kw)
            variants[name] = (e1.overlap_f1(gs, parts, 0, g, s_img) or 0.0) if g is not None else 0.0
        rows.append({"font": font_id, "char": ch, "vowel": V[jung], "final": jong > 0, "cho": L[cho],
                     "f1_rule": f_rule or 0.0, "f1_sub": f_sub or 0.0, "sub_none": got is None, "variants": variants,
                     "_img": (s_img, pieces[0], got, r_img)})
    return {"font": font_id, "rows": rows, "targets": len(targets)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["exact", "ai"])
    ap.add_argument("--fonts", type=int, default=8)
    ap.add_argument("--per-font", type=int, default=150)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    rng = random.Random(0)
    comp = json.loads((ROOT / "ml/runs/piece_quality/composite_fonts.json").read_text())["fonts"]
    fonts = [r["font"] for r in comp if r["split"] == "train" and r["composite_ratio"] >= 0.95][: args.fonts]
    print(f"{args.mode} 시험 폰트 {len(fonts)}종: {fonts}", flush=True)
    gen = ss.dm.load_gen() if args.mode == "ai" else None
    refs_chars = json.loads((ROOT / "ml/splits/chars.json").read_text())["ref"]
    allrows, t0 = [], time.time()
    for n, f in enumerate(fonts, 1):
        try:
            r = exact_test(f, args.per_font, rng) if args.mode == "exact" else ai_test(f, args.per_font, rng, gen, refs_chars)
        except Exception as e:  # 폰트별로 기록하고 계속한다
            print(f"[{n}/{len(fonts)}] {f} 실패: {e!r}", flush=True)
            continue
        rows = r["rows"]
        allrows += rows
        if rows:
            fr = np.mean([x["f1_rule"] for x in rows])
            fs = np.mean([x["f1_sub"] for x in rows])
            print(f"[{n}/{len(fonts)}] {f}: 붙은 초성 {len(rows)}개  F1 규칙 {fr:.2f} → 빼기 {fs:.2f}  ({time.time() - t0:.0f}s)", flush=True)
    if args.mode == "ai":  # 접촉 시트용 이미지는 npz로 따로 저장하고 json에는 넣지 않는다
        imgs = [r.pop("_img") for r in allrows]
        np.savez_compressed(OUT / "ai_sheet_imgs.npz", syl=np.stack([i[0] for i in imgs]),
                            rule=np.stack([i[1] for i in imgs]),
                            sub=np.stack([np.zeros_like(i[1]) if i[2] is None else i[2] for i in imgs]),
                            ref=np.stack([i[3] for i in imgs]))
    (OUT / f"{args.mode}_rows.json").write_text(json.dumps(allrows, ensure_ascii=False), encoding="utf-8")
    if not allrows:
        print("표본 없음")
        return
    a = np.array([[x["f1_rule"], x["f1_sub"]] for x in allrows])
    print(f"\n== 붙은 초성 {len(allrows)}개, 폰트 {len({x['font'] for x in allrows})}종 ==")
    print(f"F1 평균: 지금 규칙 {a[:, 0].mean():.3f} → 빼기 {a[:, 1].mean():.3f}")
    for th in (0.5, 0.7, 0.8):
        print(f"F1 ≥ {th}: 규칙 {np.mean(a[:, 0] >= th):.0%} → 빼기 {np.mean(a[:, 1] >= th):.0%}")
    print(f"빼기가 아무것도 못 남긴 비율: {np.mean([x['sub_none'] for x in allrows]):.0%}")
    if args.mode == "ai" and allrows and "variants" in allrows[0]:
        print("\n== 변형별 (같은 표본, F1) ==")
        names = ["기본(팽창1)"] + list(VARIANTS)
        cols = {n: np.array([x["f1_sub"] if n == "기본(팽창1)" else x["variants"][n] for x in allrows]) for n in names}
        for n in names:
            v = cols[n]
            print(f"  {n:10s} 평균 {v.mean():.3f}  ≥0.5 {np.mean(v >= 0.5):.0%}  ≥0.7 {np.mean(v >= 0.7):.0%}  ≥0.8 {np.mean(v >= 0.8):.0%}"
                  f"  <0.3 {np.mean(v < 0.3):.1%}")
        base = cols["기본(팽창1)"]
        for lo, hi, title in ((0, 0.5, "기본 F1 <0.5 (실패)"), (0.5, 0.75, "기본 F1 0.5~0.75 (중간)"), (0.75, 1.01, "기본 F1 ≥0.75 (좋음)")):
            m = (base >= lo) & (base < hi)
            print(f"  [{title} n={int(m.sum())}] " + "  ".join(f"{n} {cols[n][m].mean():.3f}" for n in names))
    for key in ("vowel", "final"):
        g = collections.defaultdict(list)
        for x in allrows:
            g[x[key]].append(x["f1_sub"])
        print(f"{key}별 빼기 F1:", {k: f"{np.mean(v):.2f}({len(v)})" for k, v in sorted(g.items(), key=lambda kv: str(kv[0]))})


if __name__ == "__main__":
    main()
