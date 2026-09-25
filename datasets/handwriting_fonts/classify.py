"""수집한 폰트를 필체 단위로 묶고 학습 용도를 나눈다. fetch.py 다음에 실행한다.

    uv run --no-project --with fonttools --with brotli python datasets/handwriting_fonts/classify.py

같은 필체의 굵기 변형은 기본 모델 학습에는 한 벌만 쓰고, 나머지는 굵기 변경(LoRA 등) 학습용으로 따로 둔다.
manifest.csv에 다음 열을 채운다.
  style     필체 묶음 키(출처 + 페이지/패밀리). 굵기 변형은 같은 키를 가진다
  weight    OS/2 usWeightClass(없으면 빈칸)
  use       base(기본 학습 대표) · weight_variant(굵기 변형) · duplicate(앞 출처와 같은 필체) · skip(파일 없음·오류·한글 부족)
  bundle    제작사 묶음. 학습·평가 분할의 단위다(같은 제작 공정의 필체가 양쪽에 섞이지 않게)
같은 필체가 다른 출처에서 다른 형식(ttf/woff)으로 오면 파일 해시가 달라, 음절 몇 개의 외곽 상자·폭(em 단위)으로 가려낸다.
"""

import csv
import re
import statistics
from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "manifest.csv"
MIN_HANGUL = 2350  # KS X 1001 완성형. 이보다 적으면 슬롯이 빠진다
PROBE = "가각값곽괘궤꿇뚫뷁쌍읽짧퀭힣"  # 2,350자에 있는 여러 배치의 음절
SAME_STYLE = 0.004  # 외곽 상자·폭의 em 단위 평균 차이가 이보다 작으면 같은 필체

NAME_WEIGHTS = [
    (r"thin|hairline", 100), (r"extra ?light|ultra ?light", 200), (r"light", 300), (r"medium", 500),
    (r"semi ?bold|demi ?bold", 600), (r"extra ?bold|ultra ?bold", 800), (r"black|heavy", 900), (r"bold", 700),
]


# 제작사 표기 정규화. 같은 제작사가 출처마다 다르게 적혀 있다.
MAKER_ALIASES = {
    "Yoon Design": "윤디자인", "YoonDesign Inc": "윤디자인", "윤디자인M": "윤디자인", "(주)윤디자인그룹": "윤디자인",
    "Woowahan Brothers": "우아한형제들", "Woowahan brothers": "우아한형제들",
    "JIKJI SOFT": "직지소프트", "FONTRIX": "폰트릭스", "Sandoll Communication": "산돌", "산돌X윤태호": "산돌",
    "Keris(한국교육학술정보원)": "KERIS", "keris": "KERIS", "gscaltex": "GS칼텍스", "mirae": "미래엔",
    "NAVER": "네이버", "ebs1": "EBS", "ebs2": "EBS", "asan": "아산시", "ulsan": "울산 중구", "hangria": "헬스셋",
    "Cafe24": "카페24",
}
# 여러 곳이 함께 낸 폰트(「A X B」)는 폰트 제작사 쪽으로 묶는다. 글자를 다듬는 공정이 제작사마다 같다.
STUDIOS = ["온글잎", "그리운", "윤디자인", "투게더그룹", "보이저엑스", "폰트릭스", "헤움디자인", "산돌"]
# 공유마당(gongu)은 받은 곳이라 파일 이름으로 제작사를 가린다. 여기 없으면 필체마다 따로 묶는다.
GONGU_FILES = [("gabia", "가비아"), ("BM", "우아한형제들"), ("Hakgyoansim", "KERIS"), ("Ownglyph", "온글잎")]


def bundle_of(r: dict) -> str:
    maker = r["maker"].strip()
    if r["source"] == "manual" and maker == "gongu":
        stem = Path(r["file"]).stem
        for prefix, bundle in GONGU_FILES:
            if stem.startswith(prefix):
                return bundle
        return r["style"]
    parts = [MAKER_ALIASES.get(p.strip(), p.strip()) for p in re.split(r"\s+[xX]\s+|(?<=[가-힣])X(?=[가-힣])", maker)]
    for p in parts:
        for studio in STUDIOS:
            if studio in p:
                return studio
    return MAKER_ALIASES.get(maker, parts[0])


def weight_of(path: Path) -> int | None:
    try:
        return TTFont(path, lazy=True)["OS/2"].usWeightClass
    except Exception:  # noqa: BLE001 — OS/2가 없거나 읽지 못하면 이름으로 추정한다
        return None


def weight_from_name(name: str) -> int:
    lowered = name.lower().replace("-", " ").replace("_", " ")
    for pattern, w in NAME_WEIGHTS:
        if re.search(pattern, lowered):
            return w
    return 400


def fingerprint(path: Path) -> list[float] | None:
    """`PROBE` 음절마다 (xMin, yMin, xMax, yMax, 폭)을 em 단위로 이어 붙인다."""
    try:
        font = TTFont(path)
        upm = font["head"].unitsPerEm
        cmap = font.getBestCmap()
        glyphs = font.getGlyphSet()
        out: list[float] = []
        for ch in PROBE:
            name = cmap.get(ord(ch))
            if name is None:
                return None
            pen = BoundsPen(glyphs)
            glyphs[name].draw(pen)
            box = pen.bounds or (0, 0, 0, 0)
            out += [v / upm for v in (*box, glyphs[name].width)]
        return out
    except Exception:  # noqa: BLE001 — 읽지 못하면 중복 검사에서 뺀다
        return None


def mark_same_styles(rows: list[dict]) -> None:
    """앞 출처(manifest 순서)와 같은 필체인 파일을 duplicate로 바꾼다. 같은 필체 묶음(굵기 변형)끼리는 비교하지 않는다."""
    kept: list[tuple[dict, list[float]]] = []
    for r in rows:
        if r["use"] != "candidate":
            continue
        fp = fingerprint(ROOT / r["file"])
        if fp is None:
            continue
        for first, other in kept:
            if first["style"] != r["style"] and statistics.fmean(abs(a - b) for a, b in zip(fp, other)) < SAME_STYLE:
                r["use"] = "duplicate"
                r["dup_of"] = first["file"]
                break
        else:
            kept.append((r, fp))


def style_key(r: dict) -> str:
    if r["source"] == "naver":
        return f"naver/{r['name']}"
    return f"{r['source']}/{r['page_id']}"


def main() -> None:
    rows = list(csv.DictReader(MANIFEST.open(encoding="utf-8")))
    columns = list(rows[0].keys())
    for c in ("style", "weight", "use", "bundle"):
        if c not in columns:
            columns.append(c)

    groups: dict[str, list[dict]] = {}
    for r in rows:
        r["style"] = style_key(r)
        r["bundle"] = bundle_of(r)
        path = ROOT / r["file"] if r["file"] else None
        w = weight_of(path) if path and path.exists() else None
        # 웹폰트는 굵기와 관계없이 400을 적은 경우가 많아, 400이면 파일 이름의 굵기 표기를 따른다.
        if w in (None, 400) and r["file"]:
            w = weight_from_name(Path(r["file"]).stem)
        r["weight"] = w or ""
        if not r["sha256"] or r["status"].startswith("error"):
            r["use"] = "skip"
        elif r["dup_of"]:
            r["use"] = "duplicate"
        elif not r["hangul"] or int(r["hangul"]) < MIN_HANGUL:
            r["use"] = "skip"
        else:
            r["use"] = "candidate"
    mark_same_styles(rows)
    for r in rows:
        if r["use"] == "candidate":
            groups.setdefault(r["style"], []).append(r)

    # 필체마다 400에 가장 가까운 파일을 대표로 두고, 나머지는 굵기 변형이다.
    for members in groups.values():
        members.sort(key=lambda r: (abs(int(r["weight"] or 400) - 400), -int(r["hangul"])))
        members[0]["use"] = "base"
        for r in members[1:]:
            r["use"] = "weight_variant"

    with MANIFEST.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        w.writerows(rows)

    count = {u: sum(r["use"] == u for r in rows) for u in ("base", "weight_variant", "duplicate", "skip")}
    multi = sum(len(m) > 1 for m in groups.values())
    print(f"필체 {len(groups)}종(굵기 변형이 있는 필체 {multi}) · " + " · ".join(f"{k} {v}" for k, v in count.items()))
    by_source: dict[str, int] = {}
    for r in rows:
        if r["use"] == "base":
            by_source[r["source"]] = by_source.get(r["source"], 0) + 1
    print("출처별 대표:", by_source)


if __name__ == "__main__":
    main()
