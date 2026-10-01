"""AI로 못 채우는 슬롯을 사용자에게 쓰게 하면 몇 자를 쓰게 되나.

cover_role.json(val 폰트 10종 + 사용자 글씨, 역할별 규칙)의 「깔끔한 후보가 하나도 없는 슬롯」을 모은다.
슬롯을 (a) 폰트마다 그 폰트에서 못 채운 것 (b) 여러 폰트에서 공통으로 못 채운 것으로 나눠 센다.
슬롯 하나는 그 슬롯을 쓰는 음절을 쓰면 채워진다. 한 음절은 초·중·종 슬롯을 한꺼번에 채우므로, 남은 슬롯을 가장
많이 채우는 음절을 하나씩 고르는 탐욕으로 최소 글자 수를 구한다(11,172자에서, 사용자가 쓰기 쉬운 KS X 1001을 먼저).

- 사용자 36자가 이미 직접 채운 슬롯은 「빠진 슬롯」 272개에 들어 있지 않다(pq_cover는 빠진 슬롯만 잰다).
- 실제 앱에서는 못 채운 슬롯이 폰트(=사용자)마다 다르므로 (a)의 평균이 사용자 한 명이 쓰게 될 글자 수의 추정이다.

실행: python ml/handwriting/pq_ask_cost.py
"""
import collections
import json
import subprocess
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
COVER = ROOT / "ml/runs/piece_quality/cover/cover_role.json"
COVER_SUB = ROOT / "ml/runs/piece_quality/cover/cover_sub.json"


def slot_table() -> dict:
    """음절 → 그 음절이 채우는 슬롯 집합 (Rust coverage::slots와 같은 값)."""
    out = subprocess.run(["cargo", "run", "-q", "-p", "font_core", "--example", "syllable_slots"], cwd=ROOT,
                         check=True, capture_output=True, text=True).stdout
    table = collections.defaultdict(set)
    for line in out.splitlines():
        ch, _role, slot = line.split("\t")
        table[ch].add(slot)
    return table


def ks_chars() -> set:
    text = (ROOT / "crates/font_core/src/ks_x_1001.rs").read_text(encoding="utf-8")
    return {c for c in text if 0xAC00 <= ord(c) <= 0xD7A3}


def greedy(need: set, table: dict, ks: set) -> list[str]:
    """need를 모두 덮는 음절을 탐욕으로 고른다. 채우는 수가 같으면 KS X 1001 음절을 먼저 쓴다."""
    left, chosen = set(need), []
    pool = [c for c in table if table[c] & need]
    while left:
        best = max(pool, key=lambda c: (len(table[c] & left), c in ks, -ord(c)))
        gain = table[best] & left
        if not gain:
            break
        chosen.append(best)
        left -= gain
    return chosen if not left else chosen + ["<덮지 못함>"]


def main() -> None:
    import sys
    table, ks = slot_table(), ks_chars()
    # 인자 sub: 빼기를 넣은 뒤 남는 슬롯(cover_sub.json의 no_fill_sub, 낙관 상한), 없으면 규칙만(cover_role.json의 no_clean)
    use_sub = len(sys.argv) > 1 and sys.argv[1] == "sub"
    raw = json.loads((COVER_SUB if use_sub else COVER).read_text(encoding="utf-8"))
    fonts = {k: {"no_clean": v["no_fill_sub"] if use_sub else v["no_clean"], "missing": v["missing"]}
             for k, v in raw.items() if "error" not in v}
    print("목록:", "빼기를 넣은 뒤(낙관 상한)" if use_sub else "규칙만(역할별)")
    print(f"폰트 {len(fonts)}종, 슬롯 종류 {len({s for c in table.values() for s in c})}개")

    per_font = {f: greedy(set(v["no_clean"]), table, ks) for f, v in fonts.items()}
    print("\n(a) 폰트(=사용자)마다 못 채운 슬롯을 덮으려고 추가로 쓸 글자 수 (KS X 1001 우선 탐욕):")
    for f, chars in per_font.items():
        need = len(fonts[f]["no_clean"])
        in_ks = sum(c in ks for c in chars)
        print(f"  {f:24s} 못 채운 슬롯 {need:3d} → 글자 {len(chars):3d}자 (KS X 1001 밖 {len(chars) - in_ks}자)")
    n = np.array([len(c) for c in per_font.values()])
    print(f"  → 평균 {n.mean():.0f}자 (최소 {n.min()}, 최대 {n.max()})")

    cnt = collections.Counter(s for v in fonts.values() for s in v["no_clean"])
    for th in (len(fonts), 9, 6, 3):
        common = {s for s, c in cnt.items() if c >= th}
        chars = greedy(common, table, ks)
        print(f"\n(b) 폰트 {th}종 이상에서 못 채운 슬롯 {len(common)}개 → 미리 정해 둔 글자 {len(chars)}자: {''.join(chars)}")

    # 참고: 이 글자 수를 이미 쓴 36자에 더하면 총 몇 자인가
    print(f"\n참고: 지금 기본 36자 + 추가 {n.mean():.0f}자 ≈ 총 {36 + n.mean():.0f}자. 규칙 기반 119자, 앞서 계산한 최소 54자와 비교")


if __name__ == "__main__":
    main()
