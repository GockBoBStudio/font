"""빼기를 넣으면 못 채우는 슬롯과 사용자 추가 글자 수가 얼마나 줄어드나(최종 지표).

앱과 같은 과정(slot_split.collect)으로 후보를 만들고, 초성 슬롯의 후보마다:
  rule  역할별 규칙이 깔끔하다고 본 것(지금 값. 채움의 하한)
  sub   규칙이 실패했지만 「참조 ㅇ 음절 빼기」 조각이 비지 않고 잉크가 충분한 것
빼기에는 같은 폰트로 생성한 참조 음절(같은 모음·받침, 초성 ㅇ)이 필요하다. 후보 풀에 없으면 추가로 생성하고 그 수를 센다.
시험 B(정답 F1)에서 빼기 조각의 78%가 F1≥0.7이었으므로 sub의 채움에는 그 비율(0.78)을 곱한 값도 함께 낸다.
  슬롯이 채워진다 = 깔끔한 후보가 하나라도 있다(k=후보를 다 쓴 경우).

실행: python ml/handwriting/pq_cover_sub.py [--fonts 10] [--user]
"""
import argparse
import collections
import json
import random
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "scripts"))
import pq_cover as pc  # noqa: E402
import pq_subtract as pq  # noqa: E402
import slot_split as ss  # noqa: E402

AUX = ROOT / "ml/runs/aux_data"
OUT = ROOT / "ml/runs/piece_quality/cover"
MIN_INK = 30  # 빼기 조각이 이보다 작으면 초성이 지워진 것으로 본다
PASS_RATE = 0.78  # 시험 B: 빼기 조각 중 정답 F1≥0.7 비율


def measure(ttf: Path, rng: random.Random, gen) -> dict:
    c = ss.collect(ttf)
    missing = sorted(c.missing)
    flags = pc.flags_for(c, missing, "role")
    # 빼기 대상: 초성 슬롯 후보 중 규칙 실패한 것
    todo = []  # (slot, index, ch, ref)
    for s in missing:
        if not s.startswith("초성"):
            continue
        for i, (ch, role, ok, piece) in enumerate(c.per_slot.get(s, [])):
            if not flags[s][i]:
                code = ord(ch) - 0xAC00
                todo.append((s, i, ch, pq.syl(pq.IEUNG, code % 588 // 28, code % 28)))
    refs = sorted({r for *_, r in todo})
    need_gen = [r for r in refs if r not in c.images]
    written = {ch: im for ch, im in ss.dm.render(ss.subset_ttf(ttf, "".join(c.refs))).items() if hasattr(im, "size")}
    extra = ss.dm.generate(gen, written, need_gen, batch=128) if need_gen else {}
    images = dict(c.images) | extra
    regions = dict(c.regions)
    if need_gen:
        regions.update(ss.noto_regions(need_gen))

    sub_ok = collections.defaultdict(list)
    for s, i, ch, ref in todo:
        if ref not in images or ref not in regions or ch not in regions or not hasattr(images[ref], "size"):
            sub_ok[s].append(False)
            continue
        got = pq.subtract_piece(np.asarray(images[ch], np.uint8), np.asarray(images[ref], np.uint8), regions[ch], regions[ref])
        sub_ok[s].append(got is not None and int(got.sum()) >= MIN_INK)
    res = {"missing": len(missing), "extra_generated": len(need_gen), "candidates": len(c.candidates)}
    rule_fill = {s for s in missing if any(flags[s])}
    sub_fill = {s for s in missing if any(flags[s]) or any(sub_ok.get(s, []))}
    res["rule_fill"], res["sub_fill"] = len(rule_fill), len(sub_fill)
    # 낙관 상한은 sub_fill, 보정값은 rule에서 못 채운 슬롯 중 빼기가 되는 것에 PASS_RATE를 곱한다(슬롯당 후보 여러 개면 더 좋다)
    gain = len(sub_fill) - len(rule_fill)
    res["sub_fill_adj"] = len(rule_fill) + gain * PASS_RATE
    res["no_fill_rule"] = [s for s in missing if s not in rule_fill]
    res["no_fill_sub"] = [s for s in missing if s not in sub_fill]
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts", type=int, default=10)
    ap.add_argument("--user", action="store_true")
    args = ap.parse_args()
    rng = random.Random(0)
    val = json.loads((AUX / "splits_effective.json").read_text())["val"]
    targets = [(f, pc.FONTS / f"{f.replace('/', '__')}.ttf") for f in rng.sample(val, min(args.fonts, len(val)))]
    if args.user:
        targets.insert(0, ("user/ai36", ROOT / "target/handwriting/ai36.ttf"))
    gen = ss.dm.load_gen()
    out, t0 = {}, time.time()
    for n, (name, path) in enumerate(targets, 1):
        out[name] = measure(path, rng, gen)
        r = out[name]
        print(f"[{n}/{len(targets)}] {name}: 빠진 {r['missing']} | 규칙 채움 {r['rule_fill']} → 빼기 포함 {r['sub_fill']} "
              f"(보정 {r['sub_fill_adj']:.0f}) | 추가 생성 {r['extra_generated']}자 ({time.time() - t0:.0f}s)", flush=True)
        (OUT / "cover_sub.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    m = np.mean([r["missing"] for r in out.values()])
    print(f"\n== 평균 (빠진 슬롯 {m:.0f}개) ==")
    for key, title in (("rule_fill", "규칙만(지금)"), ("sub_fill_adj", "빼기 포함(보정 0.78)"), ("sub_fill", "빼기 포함(낙관 상한)")):
        v = np.array([r[key] for r in out.values()])
        print(f"  {title:18s} 못 채우는 슬롯 평균 {(m - v.mean()):.1f}개 ({100 * (1 - v.mean() / m):.1f}%)")
    print(f"  추가 생성 참조 음절 평균 {np.mean([r['extra_generated'] for r in out.values()]):.0f}자 (후보 {np.mean([r['candidates'] for r in out.values()]):.0f}자 대비)")
    cnt = collections.Counter(s for r in out.values() for s in r["no_fill_sub"])
    print("빼기를 넣어도 못 채우는 슬롯(폰트 몇 종에서):", cnt.most_common(10))


if __name__ == "__main__":
    main()
