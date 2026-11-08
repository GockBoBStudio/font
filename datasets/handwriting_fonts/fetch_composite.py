"""분할 모델 정답용 조합형 폰트(음절 글리프가 자모 부품 참조로만 된 폰트)를 모은다. 손글씨가 아니어도, 라이선스와 무관하게 모은다.

    uv run --no-project --with fonttools --with brotli --with pillow python datasets/handwriting_fonts/fetch_composite.py

출처
- 눈누 font_page 1..2000 전체 분류: 굵기 하나를 받아 검사하고, 조합형이면 모든 굵기를 받는다(검사 기록 noonnu_scan.jsonl로 이어 받기).
- Debian 패키지: 은글꼴(core·extra), Alee, 문천역(WenQuanYi) 정흑·미흑(중국어 폰트지만 한글이 조합형이다).
- 네이버 나눔 글꼴 묶음(hangeul.naver.com zips).
- GitHub fonts-archive 조직(한글 무료 폰트 저장소 약 570개): 저장소마다 ttf(없으면 woff2) 하나를 검사하고 조합형이면 모든 굵기를 받는다(fa_scan.jsonl).
판정: 표본 300자 중 「부품 수 = 역할 수(받침 있으면 3, 없으면 2)이고 부품만으로 그려진」 음절 비율(usable) ≥ 0.15(정답은 쓸 수 있는 음절만 쓴다).
같은 디자인·굵기가 여러 출처에 있으면(윤곽이 같으면) 처음 것만 둔다(출처 순서: debian, fonts-archive, naver, noonnu). 기존 학습 폰트(ttf/)의 조합형 17종은 뺀다.
결과: composite/ttf/<출처>__<파일>.ttf(woff 압축·힌팅을 푼 ttf), composite/list.csv
"""

import csv
import hashlib
import html
import io
import json
import random
import re
import subprocess
import tarfile
import time
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTCollection, TTFont
from PIL import ImageFont

ROOT = Path(__file__).resolve().parent
DIR = ROOT / "composite"
RAW = DIR / "raw"
TTF = DIR / "ttf"
UA = {"User-Agent": "songeulkkol-dataset/0.1 (research; font collection)"}
USABLE_MIN = 0.15  # 일부 음절만 부품 참조여도 그 음절은 정답으로 쓴다
# 기존 ttf/에 이미 있는 조합형(ml/runs/piece_quality/composite_fonts.json의 17종)
KNOWN_NOONNU = {21, 22, 23, 122, 325, 887, 1049, 1087, 1356, 1466, 1687, 1765}
# 분할 모델 시험 폰트(noonnu/1687 [김씨]손글씨)와 같은 제작자([KIM]·[Kim] 파일명)라 학습에 넣으면 시험이 새어 든다
SAME_MAKER_AS_TEST = {1682, 1690}
DEBS = [
    "https://deb.debian.org/debian/pool/main/f/fonts-unfonts-core/fonts-unfonts-core_1.0.2-080608-23_all.deb",
    "https://deb.debian.org/debian/pool/main/f/fonts-unfonts-extra/fonts-unfonts-extra_1.0.2-080608+dfsg-15_all.deb",
    "https://deb.debian.org/debian/pool/main/f/fonts-alee/fonts-alee_13.3_all.deb",
    "https://deb.debian.org/debian/pool/main/f/fonts-wqy-zenhei/fonts-wqy-zenhei_0.9.45-8_all.deb",
    "https://deb.debian.org/debian/pool/main/f/fonts-wqy-microhei/fonts-wqy-microhei_0.2.0-beta-4_all.deb",
]
NAVER = ["nanum-gothic", "nanum-gothic-coding", "nanum-gothic-eco", "nanum-myeongjo", "nanum-myeongjo-eco",
         "NanumMyeongjoYetHangul", "nanum-barun-gothic", "NanumBarunGothicYetHangul", "nanum-square-round"]
FONT_EXT = (".ttf", ".otf", ".ttc", ".woff", ".woff2")
# 출처·이름이 달라도 같은 디자인인 묶음(굵기 묶음 상한을 디자인 단위로 걸기 위해 합친다)
DESIGN = {
    "fonts-archive/NanumGothic": "NanumGothic", "naver/NanumGothic Eco": "NanumGothic", "fonts-archive/NanumGothicCoding": "NanumGothic",
    "fonts-archive/NanumMyeongjo": "NanumMyeongjo", "naver/NanumMyeongjo Eco": "NanumMyeongjo",
    "fonts-archive/NanumMyeongjo-YetHangul": "NanumMyeongjo",
    "fonts-archive/NanumBarunGothic": "NanumBarunGothic", "fonts-archive/NanumBarunGothic-YetHangul": "NanumBarunGothic",
    "noonnu/1626": "KoPubBatang", "noonnu/1632": "KoPubBatang",
    "fonts-archive/KoPubDotum": "KoPubDotum", "noonnu/1635": "KoPubDotum",
    "noonnu/393": "PFStardust", "noonnu/1614": "PFStardust", "noonnu/1615": "PFStardust",
    "fonts-archive/GoormSans": "GoormSans", "noonnu/1445": "GoormSans",
    # 글자 30자의 잉크 IoU로 찾은 것(서로 다른 고딕끼리는 0.77~0.84): D2Coding 한글은 나눔바른고딕(0.98),
    # 전주 완판본 각·순(0.98), 문천역 정흑 한글은 은돋움(0.91)
    "fonts-archive/D2Coding": "NanumBarunGothic", "fonts-archive/JeonjuGak": "Jeonju", "fonts-archive/JeonjuSoon": "Jeonju",
    "debian/WenQuanYi Zen Hei": "debian/UnDotum",
}
# 기존 학습 폰트(google/nanumbrushscript)와 같은 디자인의 다른 판
DROP_GROUPS = {"fonts-archive/NanumBrush"}


def get(url: str) -> bytes:
    for t in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001 — 404는 바로, 나머지는 몇 번 다시 시도
            if "404" in str(e) or t == 3:
                raise
            time.sleep(2 + 3 * t)
    raise RuntimeError(url)


def usable(font: TTFont) -> float:
    cmap = font.getBestCmap() or {}
    have = [c for c in range(0xAC00, 0xD7A4) if c in cmap]
    if len(have) < 2000 or "glyf" not in font:
        return 0.0
    gs, ok = font.getGlyphSet(), 0
    pick = random.Random(0).sample(have, 300)
    for c in pick:
        rec = RecordingPen()
        gs[cmap[c]].draw(rec)
        n = sum(op == "addComponent" for op, _ in rec.value)
        ok += n == (3 if (c - 0xAC00) % 28 else 2) == len(rec.value)
    return ok / len(pick)


def outline_key(font: TTFont) -> str:
    """같은 디자인·굵기인가: 고정 음절 몇 자의 윤곽(1000 단위로 맞춤)을 해시한다. 출처마다 파일 바이트가 달라도 같게 나온다."""
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    cmap, gs = font.getBestCmap(), font.getGlyphSet()
    k = 1000 / font["head"].unitsPerEm
    out = []
    for ch in [c for c in "가난다한글꼴뷁" if ord(c) in cmap]:
        rec = DecomposingRecordingPen(gs)
        gs[cmap[ord(ch)]].draw(rec)
        out.append(repr([(op, [tuple(round(v * k) for v in pt) for pt in args if pt is not None]) for op, args in rec.value]))
    return hashlib.sha1("".join(out).encode()).hexdigest()


def noonnu_one(pid: int) -> dict:
    try:
        page = html.unescape(get(f"https://noonnu.cc/font_page/{pid}").decode("utf-8", "replace"))
    except Exception as e:  # noqa: BLE001
        return {"pid": pid, "err": str(e)[:80]}
    t = re.search(r"<title>([^|<]+)", page)
    m = re.search(r"제작\s*</[^>]+>\s*<[^>]+>\s*([^<]+)", page)
    rec = {"pid": pid, "name": t.group(1).strip() if t else "", "maker": m.group(1).strip() if m else ""}
    stems: dict[str, str] = {}
    for u in dict.fromkeys(re.findall(r"https://cdn\.jsdelivr\.net/gh/projectnoonnu/[^\"'()\s]+?\.(?:woff2|woff|ttf|otf)", page)):
        s = u.rsplit(".", 1)[0]
        if s not in stems or u.endswith(".woff2"):
            stems[s] = u
    urls = list(stems.values())
    rec["files"] = len(urls)
    if not urls:
        return rec
    try:
        first = get(urls[0])
        rec["usable"] = usable(TTFont(io.BytesIO(first), lazy=True))
    except Exception as e:  # noqa: BLE001
        rec["err"] = str(e)[:80]
        return rec
    if rec["usable"] >= USABLE_MIN and pid not in KNOWN_NOONNU | SAME_MAKER_AS_TEST:
        d = RAW / "noonnu" / str(pid)
        d.mkdir(parents=True, exist_ok=True)
        for i, u in enumerate(urls):
            f = d / urllib.parse.unquote(u.rsplit("/", 1)[1])
            if not f.exists():
                f.write_bytes(first if i == 0 else get(u))
    return rec


def noonnu() -> dict[str, dict]:
    log = DIR / "noonnu_scan.jsonl"
    recs = {}
    if log.exists():
        recs = {r["pid"]: r for r in map(json.loads, log.read_text().splitlines()) if "err" not in r}
    todo = [p for p in range(1, 2001) if p not in recs]
    with ThreadPoolExecutor(3) as ex:
        for i, r in enumerate(ex.map(noonnu_one, todo)):
            recs[r["pid"]] = r
            if i % 200 == 0:
                print(f"눈누 [{i}/{len(todo)}]", flush=True)
    log.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in sorted(recs.values(), key=lambda r: r["pid"])))
    return {str(r["pid"]): r for r in recs.values()}


def fa_one(repo: str, branch: str) -> dict:
    rec = {"repo": repo}
    try:
        meta = json.loads(get(f"https://data.jsdelivr.com/v1/packages/gh/fonts-archive/{repo}@{branch}?structure=flat"))
    except Exception as e:  # noqa: BLE001
        return {**rec, "err": str(e)[:80]}
    names = [f["name"] for f in meta["files"] if "/subsets/" not in f["name"]]
    # 같은 굵기의 여러 형식 중 ttf > woff2 > woff 하나만(otf는 CFF라 부품 참조가 없다)
    stems: dict[str, str] = {}
    for n in names:
        stem, ext = n.rsplit(".", 1)
        rank = {"ttf": 0, "woff2": 1, "woff": 2}.get(ext.lower())
        if rank is not None and (stem not in stems or rank < {"ttf": 0, "woff2": 1, "woff": 2}[stems[stem].rsplit(".", 1)[1].lower()]):
            stems[stem] = n
    files = sorted(stems.values())
    rec["files"] = len(files)
    if not files:
        return rec
    base = f"https://cdn.jsdelivr.net/gh/fonts-archive/{repo}@{branch}"
    try:
        first = get(base + urllib.parse.quote(files[0]))
        rec["usable"] = usable(TTFont(io.BytesIO(first), lazy=True))
    except Exception as e:  # noqa: BLE001
        return {**rec, "err": str(e)[:80]}
    if rec["usable"] >= USABLE_MIN:
        d = RAW / "fonts-archive" / repo
        d.mkdir(parents=True, exist_ok=True)
        for i, n in enumerate(files):
            f = d / Path(n).name
            if not f.exists():
                f.write_bytes(first if i == 0 else get(base + urllib.parse.quote(n)))
    return rec


def fonts_archive() -> None:
    log = DIR / "fa_scan.jsonl"
    recs = {}
    if log.exists():
        recs = {r["repo"]: r for r in map(json.loads, log.read_text().splitlines()) if "err" not in r}
    repos = []
    for page in range(1, 10):
        got = json.loads(get(f"https://api.github.com/orgs/fonts-archive/repos?per_page=100&page={page}"))
        if not got:
            break
        repos += [(r["name"], r["default_branch"]) for r in got]
    todo = [r for r in repos if r[0] not in recs]
    with ThreadPoolExecutor(6) as ex:
        for i, r in enumerate(ex.map(lambda a: fa_one(*a), todo)):
            recs[r["repo"]] = r
            if i % 100 == 0:
                print(f"fonts-archive [{i}/{len(todo)}]", flush=True)
    log.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in sorted(recs.values(), key=lambda r: r["repo"])))


def debian() -> None:
    for url in DEBS:
        name = url.rsplit("/", 1)[1].split("_")[0]
        d = RAW / "debian" / name
        if d.exists():
            continue
        deb = RAW / "debian" / url.rsplit("/", 1)[1]
        deb.parent.mkdir(parents=True, exist_ok=True)
        deb.write_bytes(get(url))
        d.mkdir()
        subprocess.run(["ar", "x", str(deb)], cwd=d, check=True)
        data = next(d.glob("data.tar.*"))
        with tarfile.open(data) as tf:
            for m in tf.getmembers():
                if m.name.lower().endswith(FONT_EXT):
                    (d / Path(m.name).name).write_bytes(tf.extractfile(m).read())
        for f in d.iterdir():
            if not f.name.lower().endswith(FONT_EXT):
                f.unlink()


def naver() -> None:
    for z in NAVER:
        d = RAW / "naver" / z
        if d.exists():
            continue
        d.mkdir(parents=True)
        with zipfile.ZipFile(io.BytesIO(get(f"https://hangeul.naver.com/hangeul_static/webfont/zips/{z}.zip"))) as zf:
            for n in zf.namelist():
                if n.lower().endswith((".ttf", ".otf")) and "__MACOSX" not in n:
                    (d / Path(n).name).write_bytes(zf.read(n))


def pil_ok(path: Path) -> bool:
    try:
        ImageFont.truetype(str(path), 100).getbbox("가")
        return True
    except OSError:
        return False


def to_ttf(font: TTFont, out: Path) -> None:
    font.flavor = None
    font.save(out)
    if not pil_ok(out):  # 힌팅 명령을 FreeType이 못 읽는 폰트(to_ttf.strip_hinting과 같다)
        for tag in ("fpgm", "prep", "cvt "):
            if tag in font:
                del font[tag]
        for name in font["glyf"].keys():
            g = font["glyf"][name]
            g.expand(font["glyf"])
            if hasattr(g, "program"):
                g.program = type(g.program)()
                g.program.fromBytecode(b"")
        font.save(out)
    if not pil_ok(out):
        out.unlink()
        raise RuntimeError("PIL이 그리지 못한다")


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    TTF.mkdir(parents=True, exist_ok=True)
    scan = noonnu()
    fonts_archive()
    debian()
    naver()
    rows, seen = [], set()
    # 기존 학습 데이터(ttf/)의 조합형과 같은 디자인은 뺀다(시험 폰트가 학습에 섞이지 않게)
    comp = json.loads((ROOT.parents[1] / "ml/runs/piece_quality/composite_fonts.json").read_text())["fonts"]
    for r in comp:
        if r["composite_ratio"] > 0:
            seen.add(outline_key(TTFont(str(ROOT / "ttf" / f"{r['font'].replace('/', '__')}.ttf"))))
    for f in sorted(RAW.rglob("*")):
        if not f.name.lower().endswith(FONT_EXT) or f.name.startswith("._"):
            continue
        source = f.relative_to(RAW).parts[0]
        fonts = list(TTCollection(str(f)).fonts) if f.suffix.lower() == ".ttc" else [TTFont(str(f))]
        for i, font in enumerate(fonts):
            u = usable(font)
            if u < USABLE_MIN:
                continue
            family, style = font["name"].getDebugName(1) or f.stem, font["name"].getDebugName(2) or ""
            key = outline_key(font)
            if key in seen:
                continue
            seen.add(key)
            group = family if source in ("debian", "naver") else f.parent.name  # 같은 디자인의 굵기 묶음(평가 분할 단위)
            meta = scan.get(group, {}) if source == "noonnu" else {}
            stem = f"{source}__{group}__{f.stem}" + (f"_{i}" if len(fonts) > 1 else "")
            stem = re.sub(r"[^\w.-]+", "_", stem)
            try:
                if not (TTF / f"{stem}.ttf").exists():
                    to_ttf(font, TTF / f"{stem}.ttf")
            except Exception as e:  # noqa: BLE001
                print(f"{stem} 변환 실패: {e}")
                continue
            if f"{source}/{group}" in DROP_GROUPS:
                continue
            rows.append({"id": f"extra/{stem}", "source": source, "group": DESIGN.get(f"{source}/{group}", f"{source}/{group}"), "family": family,
                         "style": style, "name": meta.get("name", family), "maker": meta.get("maker", ""), "usable": round(u, 2)})
    with open(DIR / "list.csv", "w", newline="", encoding="utf-8") as fo:
        w = csv.DictWriter(fo, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"조합형 파일 {len(rows)}개, 디자인 묶음 {len({r['group'] for r in rows})}개 → {DIR / 'list.csv'}")


if __name__ == "__main__":
    main()
