"""모델 학습용 한글 손글씨 폰트를 공식 무료 배포처에서 모은다.

    uv run --no-project --with fonttools --with brotli python datasets/handwriting_fonts/fetch.py

출처는 Google Fonts(한글 손글씨 계열), 네이버 나눔손글씨(클로바 109종), 그리운 무료 폰트, 눈누 「손글씨」 분류이고,
로그인·브라우저로 받은 파일은 fonts/manual/에 두면 `manual` 출처로 넣는다(`fetch.py manual`은 이것만 다시 읽는다). 유료 폰트와 미러·불법 배포처는
받지 않는다. 파일은 fonts/<출처>/에 받고(버전 관리 제외), 폰트마다 출처·라이선스 요약·한글 음절 수·중복 여부를 manifest.csv에 적는다.
이미 받은 파일은 건너뛰므로 중간에 멈춰도 다시 실행하면 이어 받는다.
"""

import csv
import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent
FONTS = ROOT / "fonts"
MANIFEST = ROOT / "manifest.csv"
USER_AGENT = "songeulkkol-dataset/0.1 (research; font collection)"
DELAY = 0.7

COLUMNS = [
    "source", "page_id", "name", "maker", "file", "url", "format", "sha256", "hangul", "tags",
    "license_ofl", "license_embed", "license_url", "flag", "status", "dup_of",
]

# 분류는 Display지만 손글씨 모양인 Google Fonts 한글 폰트. 획 분리형인지는 실험 단계에서 거른다.
GOOGLE_HANDLIKE = {"Cute Font", "Dokdo", "Kirang Haerang", "Poor Story", "Single Day", "Yeon Sung", "Stylish"}
GOOGLE_EXCLUDE = {"Nanum Gothic Coding"}  # Handwriting으로 분류됐지만 고정폭 고딕


def get(url: str, *, binary: bool = False, tries: int = 5):
    for attempt in range(tries):
        try:
            # 눈누 파일 이름에 한글이 섞여 있어 경로를 인코딩한다.
            req = urllib.request.Request(urllib.parse.quote(url, safe=":/?=&%#"), headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            time.sleep(DELAY)
            return data if binary else data.decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001 — 네트워크 오류는 다시 시도하고 마지막에만 올린다
            if attempt == tries - 1:
                raise
            print(f"  재시도 {url}: {e}", file=sys.stderr)
            time.sleep(3 * (attempt + 1))


def download(url: str, dest: Path) -> str:
    if dest.exists() and dest.stat().st_size > 0:
        return "cached"
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = get(url, binary=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(dest)
    return "ok"


def inspect(path: Path) -> tuple[str, int | None]:
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        cmap = TTFont(path, lazy=True).getBestCmap() or {}
        hangul = sum(1 for cp in cmap if 0xAC00 <= cp <= 0xD7A3)
    except Exception:  # noqa: BLE001 — 읽지 못하는 파일은 음절 수를 비워 표시한다
        hangul = None
    return sha, hangul


def row(**kw) -> dict:
    return {c: kw.get(c, "") for c in COLUMNS}


def fetch_file(r: dict, url: str, dest: Path) -> dict:
    r.update(url=url, file=str(dest.relative_to(ROOT)), format=dest.suffix.lstrip("."))
    try:
        r["status"] = download(url, dest)
        r["sha256"], hangul = inspect(dest)
        r["hangul"] = "" if hangul is None else hangul
    except Exception as e:  # noqa: BLE001
        r["status"] = f"error: {e}"
    return r


# 출처별 수집


def google() -> list[dict]:
    text = get("https://fonts.google.com/metadata/fonts")
    families = json.loads(text.removeprefix(")]}'"))["familyMetadataList"]
    rows = []
    for f in families:
        name = f["family"]
        if "korean" not in f.get("subsets", []) or name in GOOGLE_EXCLUDE:
            continue
        handwriting = f.get("category") == "Handwriting" or "Handwriting" in f.get("classifications", [])
        if not handwriting and name not in GOOGLE_HANDLIKE:
            continue
        slug = name.lower().replace(" ", "")
        listing = json.loads(get(f"https://api.github.com/repos/google/fonts/contents/ofl/{slug}"))
        for item in listing:
            if not item["name"].endswith((".ttf", ".otf")):
                continue
            r = row(source="google", page_id=slug, name=name, maker=", ".join(f.get("designers", [])),
                    tags=f.get("category", ""), license_ofl="OFL", license_url=f"https://github.com/google/fonts/blob/main/ofl/{slug}/OFL.txt",
                    flag="" if handwriting else "display")
            rows.append(fetch_file(r, item["download_url"], FONTS / "google" / item["name"]))
            print(f"google {item['name']} {r['status']}")
    return rows


def naver() -> list[dict]:
    page = html.unescape(get("https://hangeul.naver.com/fonts/search?f=nanum"))
    urls = sorted(set(re.findall(r"https://hangeul\.naver\.com/hangeul_static/webfont/clova/[^\"' ]+\.(?:ttf|otf)", page)))
    rows = []
    for url in urls:
        file = urllib.parse.unquote(url.rsplit("/", 1)[1])
        r = row(source="naver", page_id="clova", name=Path(file).stem, maker="NAVER", tags="나눔손글씨",
                license_ofl="OFL", license_url="https://help.naver.com/service/30016/contents/18088")
        rows.append(fetch_file(r, url, FONTS / "naver" / file))
        print(f"naver {file} {r['status']}")
    return rows


def lines_of(page: str) -> list[str]:
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    return [s.strip() for s in html.unescape(re.sub(r"<[^>]+>", "\n", body)).split("\n") if s.strip()]


def after(lines: list[str], label: str, skip: int = 0) -> str:
    """`label` 줄 다음(`skip`줄 건너뜀) 값. 없으면 빈 문자열."""
    try:
        return lines[lines.index(label) + 1 + skip]
    except (ValueError, IndexError):
        return ""


def griun() -> list[dict]:
    """그리운 무료 폰트. 페이지마다 공개 TTF 주소가 있고 「모든 사용 범위에서 자유롭게 사용 가능」이라 적혀 있다."""
    pages = sorted(set(re.findall(r"/fonts/[a-z0-9-]+", get("https://www.griun.co.kr/fonts"))))
    rows = []
    for page in pages:
        page_url = f"https://www.griun.co.kr{page}"
        urls = sorted(set(re.findall(r"https://d26ciffk7xlrlz\.cloudfront\.net/free-fonts/[^\"\\ ]+\.(?:ttf|otf)", get(page_url))))
        pid = page.rsplit("/", 1)[1]
        if not urls:
            rows.append(row(source="griun", page_id=pid, license_url=page_url, status="no_file"))
            continue
        for u in urls:
            file = u.rsplit("/", 1)[1]
            r = row(source="griun", page_id=pid, name=Path(file).stem, maker="그리운", tags="손글씨",
                    license_ofl="모든 사용 범위 자유", license_url=page_url)
            rows.append(fetch_file(r, u, FONTS / "griun" / file))
            print(f"griun {file} {r['status']}")
    return rows


def noonnu() -> list[dict]:
    ids: list[str] = []
    for p in range(1, 100):
        page = get(f"https://noonnu.cc/index?page={p}&category_style_ids%5B%5D=3")
        found = [i for i in dict.fromkeys(re.findall(r"/font_page/(\d+)", page)) if i not in ids]
        if not found:
            break
        ids += found
    print(f"noonnu 손글씨 {len(ids)}종")
    rows = []
    for pid in ids:
        page_url = f"https://noonnu.cc/font_page/{pid}"
        try:
            page = html.unescape(get(page_url))
        except Exception as e:  # noqa: BLE001 — 한 페이지 실패로 전체를 멈추지 않는다. 다시 실행하면 이어 받는다
            rows.append(row(source="noonnu", page_id=pid, license_url=page_url, status=f"error: {e}"))
            print(f"noonnu {pid} 페이지 오류 {e}")
            continue
        lines = lines_of(page)
        title = re.search(r"<title>([^|<]+)", page)
        name = title.group(1).strip() if title else pid
        tags = []
        if "형태" in lines:
            for s in lines[lines.index("형태") + 1:]:
                if len(s) > 6:
                    break
                tags.append(s)
        base = dict(source="noonnu", page_id=pid, name=name, maker=after(lines, "제작"), tags=" ".join(tags[:8]),
                    license_ofl=after(lines, "OFL"), license_embed=after(lines, "임베딩", 1), license_url=page_url)
        urls = [u for u in dict.fromkeys(re.findall(r"https://cdn\.jsdelivr\.net/gh/projectnoonnu/[^\"'()\s]+?\.(?:woff2|woff|ttf|otf)", page))]
        if not urls:
            rows.append(row(**base, status="no_file"))
            print(f"noonnu {pid} {name} 파일 없음")
            continue
        # 같은 굵기의 woff·woff2가 함께 있으면 woff2만 받는다.
        stems = {}
        for u in urls:
            stem = u.rsplit(".", 1)[0]
            if stem not in stems or u.endswith(".woff2"):
                stems[stem] = u
        for u in stems.values():
            file = urllib.parse.unquote(u.rsplit("/", 1)[1])
            r = fetch_file(row(**base), u, FONTS / "noonnu" / pid / file)
            rows.append(r)
            print(f"noonnu {pid} {name} {file} {r['status']}")
    return rows


WEIGHT_SUFFIX = re.compile(r"[-_ ]?(Rg|Regular|R|B|L|M|EB|Bold|Light|Medium|Thin|Black|ExtraBold|SemiBold)$", re.I)


def manual() -> list[dict]:
    """사용자·브라우저로 받아 fonts/manual/<사이트>/에 둔 파일. 압축은 미리 풀어 둔다(zip 이름 폴더).
    받은 곳과 라이선스는 gongu_candidates.csv의 view_url·license를 따른다. 같은 이름의 OTF·TTF가 있으면 TTF만 쓴다."""
    base = FONTS / "manual"
    paths = sorted(p for p in base.rglob("*") if p.suffix.lower() in (".ttf", ".otf"))
    rows = []
    for path in paths:
        if path.suffix.lower() == ".otf" and path.with_suffix(".ttf").exists():
            continue
        rel = path.relative_to(base)
        # zip을 푼 폴더(사이트/zip이름/파일)는 폴더가 한 필체다. 사이트 폴더에 바로 둔 파일은 굵기 표기를 뗀 이름이 한 필체다.
        style = "/".join(rel.parts[:2]) if len(rel.parts) > 2 else f"{rel.parts[0]}/{WEIGHT_SUFFIX.sub('', path.stem)}"
        r = row(source="manual", page_id=style, name=path.stem, maker=rel.parts[0], tags="수동 수집",
                license_url="gongu_candidates.csv", file=str(path.relative_to(ROOT)), format=path.suffix.lstrip(".").lower(),
                status="manual")
        r["sha256"], hangul = inspect(path)
        r["hangul"] = "" if hangul is None else hangul
        rows.append(r)
    print(f"manual {len(rows)}개")
    return rows


def normalize(name: str) -> str:
    return re.sub(r"[\s_\-]", "", name.lower())


def mark_duplicates(rows: list[dict]) -> None:
    """같은 파일(sha256)이 앞에 있거나, 같은 파일 이름이 앞 출처(google → naver → griun → noonnu → manual)에 있으면 `dup_of`에 그 파일을 적는다.
    이름은 다른 출처끼리만 비교한다. 한 출처 안의 같은 이름은 굵기만 다른 별개 파일이다."""
    by_sha: dict[str, str] = {}
    by_name: dict[str, tuple[str, str]] = {}
    for r in rows:
        if not r["sha256"]:
            continue
        key = normalize(Path(r["file"]).stem)
        named = by_name.get(key)
        first = by_sha.get(r["sha256"]) or (named[1] if named and named[0] != r["source"] else None)
        if first:
            r["dup_of"] = first
        by_sha.setdefault(r["sha256"], r["file"])
        by_name.setdefault(key, (r["source"], r["file"]))


def main() -> None:
    sources = {"google": google, "naver": naver, "griun": griun, "noonnu": noonnu, "manual": manual}
    chosen = sys.argv[1:] or list(sources)
    # 고른 출처만 다시 받고, 나머지 출처의 행은 기존 manifest에서 그대로 둔다.
    kept = [] if not MANIFEST.exists() else [
        {c: r.get(c, "") for c in COLUMNS} for r in csv.DictReader(MANIFEST.open(encoding="utf-8")) if r["source"] not in chosen
    ]
    fresh: list[dict] = []
    for s in chosen:
        fresh += sources[s]()
    order = list(sources)
    rows = sorted(kept + fresh, key=lambda r: order.index(r["source"]))
    for r in rows:
        r["dup_of"] = ""
    mark_duplicates(rows)
    with MANIFEST.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    files = [r for r in rows if r["sha256"]]
    unique = [r for r in files if not r["dup_of"]]
    print(f"행 {len(rows)} · 받은 파일 {len(files)} · 중복 제외 {len(unique)} → {MANIFEST}")


if __name__ == "__main__":
    main()
