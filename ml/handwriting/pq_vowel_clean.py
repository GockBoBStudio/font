"""초성 조각이 모음별·자음별로 얼마나 깔끔하게 떼어지나(역할별 규칙, D3 = train 폰트 200종의 AI 음절).

그룹 안에서 어느 모음이 초성을 잘 떼어 주는지 본다: 예) ㅘㅙㅚㅢ 중 ㅢ에서 초성이 잘 떼어지면 ㅢ 음절에서 뽑으면 된다.
표본이 모음×자음당 몇 개뿐일 수 있어 개수를 함께 낸다. 종성 유무(받침 있음/없음)도 나눈다.
실행: python ml/handwriting/pq_vowel_clean.py
"""
import collections
import json
from pathlib import Path

AUX = Path(__file__).resolve().parents[2] / "ml/runs/aux_data"
V = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
L = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
GROUPS = ["ㅏㅐㅑㅒㅓㅔㅕㅖㅣ", "ㅗㅛ", "ㅜㅠ", "ㅡ", "ㅘㅙㅚㅢ", "ㅝㅞㅟ"]


def main() -> None:
    labels = json.loads((AUX / "d3_all_pieces_labels.json").read_text(encoding="utf-8"))
    n = collections.Counter()
    ok = collections.Counter()
    for lab in labels:
        if lab["role"] != "L" or lab["label_kind"] == "broken_by_construction":
            continue
        key = (V[lab["jung"]], lab["jong"] > 0)
        n[key] += 1
        ok[key] += lab["label_kind"] == "heuristic_clean"
    print("초성 조각 깔끔 비율(역할별 규칙) — 모음별, 받침 없음 / 받침 있음")
    for g in GROUPS:
        print(f"\n[{g}]")
        for v in g:
            a, b = (ok[v, False], n[v, False]), (ok[v, True], n[v, True])
            print(f"  {v}  받침 없음 {a[0] / max(a[1], 1):4.0%} ({a[1]:4d}개)   받침 있음 {b[0] / max(b[1], 1):4.0%} ({b[1]:4d}개)")

    # 자음별: ㅗㅛ 그룹과 ㅘㅙㅚㅢ 그룹에서 어느 자음이 특히 붙는가
    cn, cok = collections.Counter(), collections.Counter()
    for lab in labels:
        if lab["role"] != "L" or lab["label_kind"] == "broken_by_construction":
            continue
        v = V[lab["jung"]]
        for gi, g in enumerate(GROUPS):
            if v in g:
                cn[gi, L[lab["cho"]]] += 1
                cok[gi, L[lab["cho"]]] += lab["label_kind"] == "heuristic_clean"
    for gi in (1, 4):
        print(f"\n[{GROUPS[gi]}] 자음별 깔끔 비율")
        row = [f"{c} {cok[gi, c] / max(cn[gi, c], 1):.0%}({cn[gi, c]})" for c in L]
        print("  " + "  ".join(row))


if __name__ == "__main__":
    main()
