"""P1: 사람이 라벨할 조각 표본(V1·V2)을 뽑는다.

V1 = val 폰트(splits_effective.json)마다 그 폰트의 참고 36자로 앱과 같은 AI 생성 → slot_split으로 조각을 떼고,
빠진 슬롯의 후보 조각에서 (역할 × 자동판정 깔끔/아님) 6칸에 고르게 뽑는다. 자동판정은 라벨러에게 보이지 않는다(치우침 방지).
V2 = 사용자 손글씨 36자(target/handwriting/ai36.ttf)에서 같은 방식으로.

실행: python ml/handwriting/pq_pool.py v1 [--total 250]   /   python ml/handwriting/pq_pool.py v2 [--total 60]
결과: ml/runs/piece_quality/v1/{name}_items.npz (음절 128×128 uint8, 조각 마스크 bool), {name}_items.json (메타)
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
import slot_split as ss  # noqa: E402

FONTS = ROOT / "datasets/handwriting_fonts/ttf"
OUT = ROOT / "ml/runs/piece_quality/v1"

# 폰트마다 같은 값이라 한 번만 계산한다(slot_table은 cargo를, noto_regions는 폰트 계산을 부른다).
_memo: dict = {}


def _cached(fn):
    def wrapper(*args):
        key = (fn.__name__, tuple(map(lambda a: tuple(a) if isinstance(a, list) else a, args)))
        if key not in _memo:
            _memo[key] = fn(*args)
        return _memo[key]
    return wrapper


ss.slot_table = _cached(ss.slot_table)
ss.noto_regions = _cached(ss.noto_regions)


def stratified(items: list[dict], n: int, rng: random.Random) -> list[dict]:
    """(역할, 깔끔) 칸마다 같은 수를 뽑는다. 모자란 칸의 몫은 다른 칸이 나눠 갖는다."""
    buckets = collections.defaultdict(list)
    for it in items:
        buckets[it["role"], it["auto_clean"]].append(it)
    for b in buckets.values():
        rng.shuffle(b)
    out = []
    keys = sorted(buckets)
    while len(out) < n and any(buckets[k] for k in keys):
        for k in keys:
            if buckets[k] and len(out) < n:
                out.append(buckets[k].pop())
    return out


def pieces_of(name: str, ttf: Path, per_font: int, rng: random.Random) -> list[dict]:
    c = ss.collect(ttf)
    flat = [(slot, ch, role, ok, piece) for slot, cands in c.per_slot.items() for ch, role, ok, piece in cands
            if piece.any()]
    picks = stratified([{"slot": s, "ch": ch, "role": role, "auto_clean": bool(ok), "piece": piece}
                        for s, ch, role, ok, piece in flat], per_font, rng)
    for p in picks:
        p["font"] = name
        p["syllable"] = np.asarray(c.images[p["ch"]], np.uint8)
    return picks


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("which", choices=["v1", "v2"])
    ap.add_argument("--total", type=int, default=None)
    ap.add_argument("--per-font", type=int, default=24, help="폰트마다 미리 뽑아 둘 후보 수(이 중에서 전체 표본을 고른다)")
    ap.add_argument("--seed", type=int, default=20260930)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    OUT.mkdir(parents=True, exist_ok=True)

    pool, skipped = [], []
    t0 = time.time()
    if args.which == "v1":
        fonts = json.loads((ROOT / "ml/runs/aux_data/splits_effective.json").read_text())["val"]
        total = args.total or 250
        for i, f in enumerate(fonts, 1):
            path = FONTS / f"{f.replace('/', '__')}.ttf"
            try:
                got = pieces_of(f, path, args.per_font, rng)
                pool += got
                print(f"[{i}/{len(fonts)}] {f} {len(got)}개 ({time.time() - t0:.0f}s)", flush=True)
            except Exception as e:  # 참고 글자가 폰트에 없는 등. 폰트별로 기록하고 계속한다.
                skipped.append({"font": f, "reason": repr(e)})
                print(f"[{i}/{len(fonts)}] {f} 건너뜀: {e!r}", flush=True)
    else:
        total = args.total or 60
        pool = pieces_of("user/ai36", ROOT / "target/handwriting/ai36.ttf", 10_000, rng)

    chosen = stratified(pool, total, rng)
    rng.shuffle(chosen)  # 라벨러가 폰트·역할 순서를 짐작하지 못하게 섞는다
    items = [{"id": f"{args.which}-{i:04d}", "set": args.which, "font": p["font"], "char": p["ch"], "role": p["role"],
              "slot": p["slot"], "auto_clean": p["auto_clean"]} for i, p in enumerate(chosen)]
    np.savez_compressed(OUT / f"{args.which}_items.npz",
                        syllables=np.stack([p["syllable"] for p in chosen]),
                        pieces=np.stack([p["piece"] for p in chosen]))
    (OUT / f"{args.which}_items.json").write_text(json.dumps({"items": items, "skipped": skipped, "pool": len(pool)},
                                                             ensure_ascii=False, indent=1), encoding="utf-8")
    cnt = collections.Counter((it["role"], it["auto_clean"]) for it in items)
    print(f"표본 {len(items)}개 (풀 {len(pool)}개), 칸별 {dict(sorted(cnt.items()))}, 건너뛴 폰트 {len(skipped)}개, "
          f"{time.time() - t0:.0f}s → {OUT}")


if __name__ == "__main__":
    main()
