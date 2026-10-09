"""학습에 써도 되는 폰트를 약관 원문으로 가려 license_audit.csv에 적는다. classify.py 다음에 실행한다.

    uv run --no-project --with fonttools --with brotli python datasets/handwriting_fonts/license_audit.py

manifest의 기본 학습 대표(use=base) 가운데 약관 요약이 허용인 폰트만 본다. 약관 페이지(fonts/_license/에 캐시, 버전 관리 제외)와
폰트 파일 안 라이선스 문구(name 0·13·14)에서 AI·기계 학습 관련 단어를 찾고, 걸리면 사람이 읽도록 tier를 review로 둔다.
  A       OFL이거나 수정·재배포까지 허용(학습에 가장 안전)
  B       사용은 자유지만 폰트 파일 개작·수정 금지(그리운). 학습은 파일을 고치지 않으므로 쓸 수는 있으나 A가 부족할 때만
  review  약관에 AI·학습 관련 단어가 있다. 원문을 읽고 판단한다
요약이 「수정·복제·배포 및 유료 판매 모두 금지」이거나 비어 있는 폰트는 넣지 않는다(학습에 쓰지 않는다).
"""

import csv
import datetime
import hashlib
import html
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "fonts" / "_license"
OUT = ROOT / "license_audit.csv"
ALLOWED = {"OFL": "A", "폰트 파일 수정·복제·배포 가능": "A", "모든 사용 범위 자유": "B"}
KEYWORDS = re.compile(r"\bAI\b|인공\s*지능|머신\s*러닝|기계\s*학습|딥\s*러닝|학습|데이터\s*셋|생성형|machine learning|training", re.I)
# 학습 금지와 무관한데 걸리는 문구(제작자 표기·사용범위 예시·소개 해시태그·깃허브 메뉴)
IGNORE = re.compile(r"CLOVA AI OCR|학습지|#\s*인공지능과손글씨")


def page_text(url: str) -> str:
    # 깃허브 화면은 메뉴 문구(AI 등)가 섞이므로 원문 파일을 받는다.
    url = re.sub(r"^https://github\.com/([^/]+/[^/]+)/blob/", r"https://raw.githubusercontent.com/\1/", url)
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / (hashlib.md5(url.encode()).hexdigest() + ".html")
    if not path.exists():
        req = urllib.request.Request(urllib.parse.quote(url, safe=":/?=&%#"), headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            path.write_bytes(r.read())
        time.sleep(0.5)
    t = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", path.read_text("utf-8", "replace"))
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t)))


def hits(text: str) -> list[str]:
    out = []
    for m in KEYWORDS.finditer(text):
        ctx = text[max(0, m.start() - 60):m.end() + 60]
        if not IGNORE.search(ctx):
            out.append(ctx.strip())
    return out


def main() -> None:
    rows = [r for r in csv.DictReader(open(ROOT / "manifest.csv")) if r["use"] == "base" and r["license_ofl"] in ALLOWED]
    today = datetime.date.today().isoformat()
    out = []
    for r in rows:
        found = hits(page_text(r["license_url"])) if r["license_url"].startswith("http") else []
        font = TTFont(str(ROOT / r["file"]), lazy=True)
        for rec in font["name"].names:
            if rec.nameID in (0, 13, 14):
                found += hits(rec.toUnicode())
        tier = "review" if found else ALLOWED[r["license_ofl"]]
        out.append({"style": r["style"], "source": r["source"], "name": r["name"], "license": r["license_ofl"],
                    "license_url": r["license_url"], "tier": tier, "evidence": " | ".join(found)[:300], "checked": today})
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    tiers = {t: sum(o["tier"] == t for o in out) for t in ("A", "B", "review")}
    print(f"{len(out)}종 → {OUT.name}: {tiers}")


if __name__ == "__main__":
    main()
