"""기본 필체 폰트를 ttf로 모으고 글자 목록을 만든다.

    uv run --no-project --with fonttools --with brotli --with pillow python datasets/handwriting_fonts/to_ttf.py

manifest.csv의 use="base" 폰트(568종)를 fontTools로 읽어 woff/woff2 압축을 풀고 ttf/ 폴더에 저장한다.
각 폰트마다 실제 렌더링 가능한 한글 음절(U+AC00~U+D7A3) 목록을 .txt로 추출하고,
전체 결과를 ttf_report.csv에 기록한다.
"""

import csv
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import ImageFont

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "manifest.csv"
TTF_DIR = ROOT / "ttf"
REPORT = ROOT / "ttf_report.csv"


def strip_hinting(font: TTFont) -> None:
    """TrueType 힌팅 명령을 뺀다. 윤곽은 그대로다.

    나눔손글씨 일부는 힌팅 명령을 FreeType이 처리하지 못해 PIL에서 모든 글자가
    OSError("too many function definitions")를 낸다(원본도 같다).
    """
    for tag in ("fpgm", "prep", "cvt "):
        if tag in font:
            del font[tag]
    glyf = font["glyf"]
    for name in glyf.keys():
        glyph = glyf[name]
        glyph.expand(glyf)
        if hasattr(glyph, "program"):
            glyph.program = type(glyph.program)()
            glyph.program.fromBytecode(b"")


def pil_loads(path: Path) -> bool:
    try:
        ImageFont.truetype(str(path), 100).getbbox("가")
        return True
    except OSError:
        return False


def main() -> None:
    if not MANIFEST.exists():
        raise FileNotFoundError(f"manifest.csv를 찾을 수 없습니다: {MANIFEST}")

    rows = list(csv.DictReader(MANIFEST.open(encoding="utf-8")))
    base_rows = [r for r in rows if r.get("use") == "base"]

    if len(base_rows) != 568:
        raise RuntimeError(
            f"use='base' 행 수가 568개가 아닙니다 (실제: {len(base_rows)}개). 실행을 중단합니다."
        )

    # style 중복 검증
    styles = [r["style"] for r in base_rows]
    if len(set(styles)) != len(styles):
        duplicates = [s for s in styles if styles.count(s) > 1]
        raise RuntimeError(f"style 값이 중복됩니다: {set(duplicates)}")

    TTF_DIR.mkdir(parents=True, exist_ok=True)
    prev_status = {}
    if REPORT.exists():
        prev_status = {r["style"]: r["status"] for r in csv.DictReader(REPORT.open(encoding="utf-8"))}

    report_rows: list[dict] = []
    success_count = 0
    fail_count = 0
    less_than_2350 = 0
    equal_11172 = 0

    for r in base_rows:
        style = r["style"]
        source_rel = r["file"]
        source_path = ROOT / source_rel
        out_stem = style.replace("/", "__")
        out_ttf = TTF_DIR / f"{out_stem}.ttf"
        out_txt = TTF_DIR / f"{out_stem}.txt"

        # 이미 ttf와 txt가 둘 다 있으면 변환 건너뛰기
        if out_ttf.exists() and out_txt.exists():
            try:
                txt_content = out_txt.read_text(encoding="utf-8")
                hangul_count = len(txt_content)
                status = prev_status.get(style, "ok")
                success_count += 1
                if hangul_count < 2350:
                    less_than_2350 += 1
                if hangul_count == 11172:
                    equal_11172 += 1
                report_rows.append({
                    "style": style,
                    "source_file": source_rel,
                    "out_file": f"ttf/{out_stem}.ttf",
                    "hangul_renderable": hangul_count,
                    "status": status,
                })
                continue
            except Exception as e:
                # 읽기 실패 시 재변환 진행
                pass

        try:
            # 1. 폰트 변환
            font = TTFont(source_path)
            font.flavor = None
            font.save(out_ttf)
            status = "ok"
            if not pil_loads(out_ttf) and "glyf" in font:
                strip_hinting(font)
                font.save(out_ttf)
                status = "ok: hinting removed"
            if not pil_loads(out_ttf):
                raise RuntimeError("PIL이 이 폰트를 그리지 못한다")

            # 2. 글자 목록 추출 (한글 음절 U+AC00~U+D7A3)
            cmap = font.getBestCmap() or {}
            hangul_candidates = [
                chr(cp) for cp in sorted(cmap.keys()) if 0xAC00 <= cp <= 0xD7A3
            ]

            # 3. 실제 렌더링 가능 여부 확인
            img_font = ImageFont.truetype(str(out_ttf), 100)
            valid_chars = []
            for ch in hangul_candidates:
                try:
                    bbox = img_font.getbbox(ch)
                    if bbox is not None:
                        w = bbox[2] - bbox[0]
                        h = bbox[3] - bbox[1]
                        if w > 0 and h > 0:
                            valid_chars.append(ch)
                except Exception:
                    continue

            # 4. .txt 파일 저장
            txt_content = "".join(valid_chars)
            out_txt.write_text(txt_content, encoding="utf-8")

            hangul_count = len(valid_chars)
            success_count += 1
            if hangul_count < 2350:
                less_than_2350 += 1
            if hangul_count == 11172:
                equal_11172 += 1

            report_rows.append({
                "style": style,
                "source_file": source_rel,
                "out_file": f"ttf/{out_stem}.ttf",
                "hangul_renderable": hangul_count,
                "status": status,
            })

        except Exception as e:
            err_msg = str(e).strip().replace("\n", " ")
            status = f"error: {err_msg}"
            fail_count += 1
            report_rows.append({
                "style": style,
                "source_file": source_rel,
                "out_file": f"ttf/{out_stem}.ttf",
                "hangul_renderable": 0,
                "status": status,
            })

    # 요약 파일 ttf_report.csv 저장
    with REPORT.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["style", "source_file", "out_file", "hangul_renderable", "status"],
        )
        writer.writeheader()
        writer.writerows(report_rows)

    print(f"성공 수: {success_count}")
    print(f"실패 수: {fail_count}")
    print(f"hangul_renderable < 2350 폰트 수: {less_than_2350}")
    print(f"hangul_renderable == 11172 폰트 수: {equal_11172}")


if __name__ == "__main__":
    main()
