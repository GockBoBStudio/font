"""학습·평가 분할 파일을 만든다(docs/ML_PLAN.md 「준비 단계」 3·4).

    uv run --no-project python ml/splits/make_splits.py

- dm_split.json    DM-Font 실험(kor_split.json)의 어비 폰트 중 우리에게 있는 것. 0·2단계 비교용
- maker_split.json 제작사 묶음(manifest.csv의 bundle) 단위로 나눈 학습·검증·평가 필체
- chars.json       KS X 1001 2,350자를 학습 90%·처음 보는 글자 10%로 나누고, 완성형 밖 평가 글자를 뽑는다

시드를 고정해 몇 번을 돌려도 같은 파일이 나온다. 필체 값은 manifest.csv의 style이고,
ttf 파일 이름은 style의 "/"를 "__"로 바꾼 것이다(datasets/handwriting_fonts/to_ttf.py).
"""

import csv
import json
import random
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
FONTS = ROOT / "datasets/handwriting_fonts"
KOR = ROOT / "ml/vendor/fewshot-font-generation/data/kor"
DM_SPLIT = ROOT / "ml/vendor/dmfont/meta/kor_split.json"
SEED = 20260925

# 평가에 넣지 않는 묶음. 어비는 DM 분할 비교용이고, 나눔손글씨(109종)를 빼면 학습 필체가 크게 준다.
TRAIN_ONLY = {"어비", "네이버"}
# 한 묶음이 평가를 차지하지 않게, 이보다 큰 묶음(그리운 75·온글잎 40·KERIS 37·미래엔 25 등)은 학습에만 쓴다.
MAX_EVAL_BUNDLE = 10
N_VAL, N_TEST = 30, 50  # 필체 수 (가정)
N_OUTSIDE_KS = 500  # 완성형 밖 평가 글자 수 (가정)


def write(name: str, data: dict) -> None:
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def ttf_stem(style: str) -> str:
    return style.replace("/", "__")


def glyphs(style: str) -> set[str]:
    return set((FONTS / "ttf" / f"{ttf_stem(style)}.txt").read_text(encoding="utf-8"))


def jamo(ch: str) -> tuple[int, int, int]:
    i = ord(ch) - 0xAC00
    return i // 588, i % 588 // 28, i % 28


def ks_x_1001() -> list[str]:
    chars = [bytes([a, b]).decode("cp949") for a in range(0xB0, 0xC9) for b in range(0xA1, 0xFF)]
    assert len(chars) == 2350
    return chars


def dm_split(base: list[dict]) -> dict:
    """kor_split.json의 폰트 파일 이름을 우리 파일 이름과 맞춘다(대소문자·공백·-Regular 무시)."""
    norm = lambda s: re.sub(r"[^a-z0-9]", "", re.sub(r"(-regular)?\.(ttf|otf|woff2?)$", "", s.lower()))
    ours = {norm(Path(r["file"]).name): r["style"] for r in base if r["bundle"] == "어비"}
    split = json.loads(DM_SPLIT.read_text(encoding="utf-8"))
    out = {"source": "clovaai/dmfont meta/kor_split.json"}
    for key, name in (("train", "train"), ("valid", "test")):
        fonts = split[key]["fonts"]
        out[name] = sorted(ours[norm(f)] for f in fonts if norm(f) in ours)
        out[f"{name}_missing"] = sorted(f for f in fonts if norm(f) not in ours)
    out["train_chars"] = json.loads((KOR / "train_chars.json").read_text(encoding="utf-8"))
    out["test_unseen_chars"] = json.loads((KOR / "val_unseen_chars.json").read_text(encoding="utf-8"))
    return out


def maker_split(base: list[dict], full: set[str]) -> dict:
    by_bundle = defaultdict(list)
    for r in base:
        by_bundle[r["bundle"]].append(r["style"])
    eligible = sorted(b for b, s in by_bundle.items() if b not in TRAIN_ONLY and len(s) <= MAX_EVAL_BUNDLE)
    random.Random(SEED).shuffle(eligible)
    test, val = [], []
    for b in eligible:
        if len(test) < N_TEST:
            test += by_bundle[b]
        elif len(val) < N_VAL:
            val += by_bundle[b]
    held = set(test) | set(val)
    bundles = {part: sorted({r["bundle"] for r in base if r["style"] in styles})
               for part, styles in (("val", val), ("test", test))}
    return {
        "seed": SEED,
        "rule": f"묶음 단위. {sorted(TRAIN_ONLY)}와 필체가 {MAX_EVAL_BUNDLE}종보다 많은 묶음은 학습에만 둔다",
        "train": sorted(r["style"] for r in base if r["style"] not in held),
        "val": sorted(val),
        "test": sorted(test),
        "val_bundles": bundles["val"],
        "test_bundles": bundles["test"],
        # T3(완성형 밖 평가)에 쓰는 평가 필체: 11,172자를 모두 그리는 것
        "test_full_11172": sorted(s for s in test if s in full),
    }


def ks_ref(ref: list[str]) -> list[str]:
    """참고 36자의 '훟'(KS X 1001 밖)을 같은 중성 ㅜ·종성 ㅎ을 덮는 '뭏'으로 바꾼다.

    2,350자만 담은 폰트에는 '훟'이 없어 평가 필체 대부분이 참고 36자를 다 그리지 못한다.
    """
    out = ["뭏" if c == "훟" else c for c in ref]
    assert len(set(out)) == len(ref) and set(out) <= set(ks_x_1001())
    assert [len({jamo(c)[k] for c in out}) for k in range(3)] == [19, 21, 28]
    return out


def chars_split(ref: list[str]) -> dict:
    ks = ks_x_1001()
    ref = ks_ref(ref)
    rest = [c for c in ks if c not in ref]
    rng = random.Random(SEED)
    while True:
        rng.shuffle(rest)
        n_unseen = round(len(ks) * 0.1)
        unseen, train = rest[:n_unseen], rest[n_unseen:] + ref
        seen = [set(j[k] for j in map(jamo, train)) for k in range(3)]
        if len(seen[0]) == 19 and len(seen[1]) == 21 and len(seen[2]) == 28:
            break
    ks_set = set(ks)
    outside = [chr(c) for c in range(0xAC00, 0xD7A4) if chr(c) not in ks_set]
    return {
        "seed": SEED,
        "rule": "참고 글자(ref)는 학습에 두고, KS X 1001 2,350자의 나머지를 90/10으로 나눈다. 학습 글자가 초성 19·중성 21·종성 28(없음 포함)을 모두 덮는다",
        # 공개 코드 ref_chars.json 36자에서 KS X 1001 밖인 '훟'을 '뭏'으로 바꾼 것. 제작사 분할 실험의 참고 글자
        "ref": ref,
        "train": sorted(train),
        "test_unseen": sorted(unseen),
        "test_outside_ks": sorted(random.Random(SEED).sample(outside, N_OUTSIDE_KS)),
    }


def main() -> None:
    rows = list(csv.DictReader((FONTS / "manifest.csv").open(encoding="utf-8")))
    base = [r for r in rows if r["use"] == "base"]
    full = {r["style"] for r in base if len(glyphs(r["style"])) == 11172}
    ref = list(json.loads((KOR / "ref_chars.json").read_text(encoding="utf-8")))  # 36자 문자열

    dm = dm_split(base)
    maker = maker_split(base, full)
    chars = chars_split(ref)
    write("dm_split.json", dm)
    write("maker_split.json", maker)
    write("chars.json", chars)

    # 평가 필체가 평가 글자를 모두 그리는지 확인한다(빠진 글자는 평가에서 제외해야 한다).
    need = set(ks_x_1001())
    held = maker["val"] + maker["test"]
    short = [s for s in held if not need <= glyphs(s)]
    no_ref = [s for s in held if not set(chars["ref"]) <= glyphs(s)]
    print(f"DM: 학습 {len(dm['train'])} · 평가 {len(dm['test'])} (없음 {len(dm['train_missing'])}+{len(dm['test_missing'])})")
    print(f"제작사: 학습 {len(maker['train'])} · 검증 {len(maker['val'])}({len(maker['val_bundles'])}묶음)"
          f" · 평가 {len(maker['test'])}({len(maker['test_bundles'])}묶음, 11,172자 {len(maker['test_full_11172'])})")
    print(f"글자: 학습 {len(chars['train'])} · 처음 보는 {len(chars['test_unseen'])} · 완성형 밖 {len(chars['test_outside_ks'])}")
    print(f"검증·평가 필체 중 2,350자를 다 그리지 못하는 것: {short}")
    print(f"검증·평가 필체 중 참고 36자를 다 그리지 못하는 것: {len(no_ref)}/{len(held)}")


if __name__ == "__main__":
    main()
