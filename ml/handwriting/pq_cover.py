"""규칙(자동 깔끔)만으로 빠진 슬롯을 얼마나 채울 수 있나: 붙은 글자를 버려도 후보를 더 만들면 커버되는가.

폰트마다 앱과 같은 과정(slot_split.collect: 참고 36자 → 빠진 슬롯의 후보 음절 전부 생성 → 조각 떼기)을 돌려,
슬롯마다 깔끔한 후보가 (a) 하나라도 있는지 (b) 후보를 k개만 뽑을 때 하나라도 있을 확률을 잰다.
(b)는 후보 풀에서 무작위로 k개를 200번 뽑아 평균한다. 깔끔한 후보가 없는 슬롯은 사용자 추가 작성 요청이 된다.

실행: python ml/handwriting/pq_cover.py [--fonts N] [--user]
결과: ml/runs/piece_quality/cover/cover.json, 표는 표준 출력
"""
import argparse
import collections
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/handwriting"))
sys.path.insert(0, str(ROOT / "scripts"))
import slot_split as ss  # noqa: E402

FONTS = ROOT / "datasets/handwriting_fonts/ttf"
OUT = ROOT / "ml/runs/piece_quality/cover"
KS = (1, 2, 3, 5, 10, 20)

# slot_table(cargo)과 noto_regions(폰트 계산)는 폰트마다 같으므로 한 번만 계산한다.
_memo: dict = {}
for _name in ("slot_table", "noto_regions"):
    _fn = getattr(ss, _name)

    def _wrap(*a, _fn=_fn, _name=_name):
        key = (_name, tuple(tuple(x) if isinstance(x, list) else x for x in a))
        if key not in _memo:
            _memo[key] = _fn(*a)
        return _memo[key]
    setattr(ss, _name, _wrap)


def per_role_clean(img: np.ndarray, masks: list, r: int) -> bool:
    """split()의 음절 전체 조건(every_role) 없이 역할 하나만 본다: 그 역할에 걸친 모든 덩어리가 그 역할에 PURE 이상."""
    ink = img < ss.INK
    labels, n = ndimage.label(ink, structure=np.ones((3, 3)))
    sizes = ndimage.sum(ink, labels, range(1, n + 1))
    comps = [labels == k + 1 for k in range(n) if sizes[k] >= ss.MIN_PIXELS]
    fr = [[(comp & m).sum() / comp.sum() for m in masks] for comp in comps]
    touching = [f for f in fr if f[r] >= ss.TOUCH]
    return bool(touching) and all(f[r] >= ss.PURE for f in touching)


def flags_for(c, missing, rule: str) -> dict:
    """슬롯마다 후보의 깔끔 여부. rule: 'syllable'(split()의 음절 전체 규칙) / 'role'(역할별)."""
    out = {}
    for s in missing:
        row = []
        for ch, role, ok, piece in c.per_slot.get(s, []):
            if not piece.any():
                row.append(False)
            elif rule == "syllable":
                row.append(bool(ok))
            else:
                img = np.asarray(c.images[ch])
                masks = ss.role_masks(*c.regions[ch], img)
                row.append(masks is not None and per_role_clean(img, masks, "LVT".index(role)))
        out[s] = row
    return out


def measure(ttf: Path, rng: random.Random, rule: str = "role") -> dict:
    c = ss.collect(ttf)
    missing = sorted(c.missing)
    flags = flags_for(c, missing, rule)
    has_cand = sum(1 for s in missing if any(flags[s]))
    by_role = collections.defaultdict(lambda: [0, 0])  # [전체, 깔끔한 후보가 하나라도 있음]
    for s in missing:
        by_role[s.split()[0]][0] += 1
        by_role[s.split()[0]][1] += bool(any(flags[s]))
    at_k = {}
    for k in KS:
        hits = []
        for s in missing:
            f = flags[s]
            if not f:
                hits.append(0.0)
            else:
                hits.append(np.mean([any(rng.sample(f, min(k, len(f)))) for _ in range(200)]))
        at_k[k] = float(np.mean(hits))
    return {"missing": len(missing), "with_clean": has_cand,
            "candidates_per_slot": float(np.mean([len(c.per_slot.get(s, [])) for s in missing])),
            "clean_rate": float(np.mean([np.mean(f) for f in flags.values() if f])),
            "by_role": {r: v for r, v in by_role.items()}, "at_k": at_k,
            "no_clean": [s for s in missing if not any(flags[s])]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts", type=int, default=10)
    ap.add_argument("--user", action="store_true", help="사용자 손글씨(ai36.ttf)도 잰다")
    ap.add_argument("--rule", choices=["syllable", "role"], default="role", help="깔끔 판정: 음절 전체(지금 앱) / 역할별")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    rng = random.Random(0)
    val = json.loads((ROOT / "ml/runs/aux_data/splits_effective.json").read_text())["val"]
    targets = [(f, FONTS / f"{f.replace('/', '__')}.ttf") for f in rng.sample(val, min(args.fonts, len(val)))]
    if args.user:
        targets.insert(0, ("user/ai36", ROOT / "target/handwriting/ai36.ttf"))
    res, t0 = {}, time.time()
    for n, (name, path) in enumerate(targets, 1):
        try:
            res[name] = measure(path, rng, args.rule)
            r = res[name]
            print(f"[{n}/{len(targets)}] {name}: 빠진 {r['missing']} 중 깔끔한 후보 있음 {r['with_clean']}, "
                  f"k=5 {r['at_k'][5]:.0%} k=10 {r['at_k'][10]:.0%} ({time.time() - t0:.0f}s)", flush=True)
        except Exception as e:  # 폰트별로 기록하고 계속한다
            res[name] = {"error": repr(e)}
            print(f"[{n}/{len(targets)}] {name} 실패: {e!r}", flush=True)
        (OUT / f"cover_{args.rule}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = [r for r in res.values() if "error" not in r]
    print(f"\n== 요약 {len(ok)}개 폰트, 실패 {len(res) - len(ok)}개 ==")
    print(f"빠진 슬롯 평균 {np.mean([r['missing'] for r in ok]):.0f}개, 후보 생성 전체 기준 깔끔한 후보가 있는 슬롯 "
          f"{np.mean([r['with_clean'] / r['missing'] for r in ok]):.1%} (최소 {min(r['with_clean'] / r['missing'] for r in ok):.1%})")
    print("슬롯당 후보 수 평균 %.1f, 후보 하나가 깔끔할 확률 평균 %.1f%%" % (
        np.mean([r["candidates_per_slot"] for r in ok]), 100 * np.mean([r["clean_rate"] for r in ok])))
    for k in KS:
        v = [r["at_k"][k] for r in ok]
        print(f"후보 {k:2d}개를 뽑으면 채워지는 슬롯: 평균 {np.mean(v):.1%} (최소 {min(v):.1%}, 최대 {max(v):.1%})")
    for role in ("초성", "중성", "종성"):
        tot = sum(r["by_role"][role][0] for r in ok)
        got = sum(r["by_role"][role][1] for r in ok)
        print(f"  {role}: 깔끔한 후보가 있는 슬롯 {got}/{tot} ({got / tot:.1%})")
    cnt = collections.Counter(s for r in ok for s in r["no_clean"])
    print("가장 자주 못 채워지는 슬롯:", cnt.most_common(8))


if __name__ == "__main__":
    main()
