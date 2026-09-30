"""작성 화면의 흐린 안내 글자용 글꼴과 음절별 역할 영역 표를 만든다(JAMO_PIPELINE 「흐린 안내 글자」).

- 입력: Noto Sans KR(OFL) `experiments/composition-level/fonts/NotoSansKR-Static400.ttf`(gitignore 대상, 로컬 파일).
  음절 목록은 `cargo run -p font_core --example guide_syllables`로 받는다(`coverage::guide_syllables`).
- 출력 1: `apps/android/app/src/main/assets/guide/NotoSansKR-guide.ttf`. 목록 음절만 남긴 부분 글꼴. iOS도 이 파일을 번들 자원으로 참조한다(`apps/ios/project.yml`).
- 출력 2: `crates/font_core/src/guide_data.rs`. 음절마다 초·중·종성 구역(음절 칸 [0,1]², y 아래, 사각형 1~2개).
- 확인용: `target/guide_check.png`. 흐린 글자 위에 역할 구역을 칠한 한 장. 목록을 바꾸면 다시 실행하고 눈으로 본다.

역할 영역은 칸 전체를 초·중·종성으로 나눈 구역이다. 따라 쓰기 틀이 아니라 사람마다 다른 필체를 넉넉히 받는 자리이며,
나중에 한 번에 쓴 획을 역할로 나눌 때 어느 구역에 그렸는지의 기준이 된다. 경계는 안내 글자의 자모 사이 빈틈 한가운데다.
- 종성: 초성·중성 아래 끝과 종성 위 끝의 가운데 선 아래 전체.
- 세로 배치(ㅏ): 초성 오른쪽 끝과 중성 왼쪽 끝의 가운데 세로선. 가로 배치(ㅗ): 초성 아래 끝과 중성 위 끝의 가운데 가로선.
- 섞임 배치(ㅘ): 초성은 왼쪽 위, 중성은 오른쪽 세로 부분과 아래 가로 부분을 합친 ㄱ자 구역.

자모 윤곽은 추측해 나누지 않는다. Noto는 조합형 자모(U+1100–11FF)를 ljmo/vjmo/tjmo로 음절 모양에 맞춰 바꾸므로,
완성형 글리프를 뺀 글꼴로 자모 열을 모양 잡으면(hb-shape) 자모마다 글리프가 따로 나온다. 모양은 완성형과 거의 같다.

한글 글리프는 폭 920이고 세로는 em 상자 −120..880이다. 앱은 칸 한 변을 1em으로 두고 가로 가운데 정렬로 그리므로
x = (u + (1000 − 920)/2) / 1000, y = (880 − v) / 1000 이다(`EmBox::DEFAULT`와 같은 세로 매핑).

`python3 scripts/gen_guide.py` (fontTools, Pillow, hb-shape 필요)
"""
import json
import subprocess
import tempfile
from pathlib import Path

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "experiments/composition-level/fonts/NotoSansKR-Static400.ttf"
FONT_OUT = ROOT / "apps/android/app/src/main/assets/guide/NotoSansKR-guide.ttf"
TABLE_OUT = ROOT / "crates/font_core/src/guide_data.rs"
CHECK_OUT = ROOT / "target/guide_check.png"
UPM, ASCENT, ADVANCE = 1000, 880, 920
FAMILY = "Noto Sans KR Guide"
OVERLAP = 0.03  # 이만큼까지 겹친 두 자모는 가운데로 가른다(칸 한 변 비율)
STEM = 0.3  # 이보다 높은 중성 조각은 긴 세로획(ㅣ)이다(칸 한 변 비율)
MIN_BAND = 0.25  # 역할 띠의 최소 폭(칸 한 변 비율). `font_core::guide` 테스트의 `MIN_BAND`와 같다.


def syllables():
    """음절 → (l, v, t, 배치). 분해·배치는 `font_core::jamo`의 것을 받는다."""
    out = subprocess.run(["cargo", "run", "-q", "-p", "font_core", "--example", "guide_syllables"],
                         cwd=ROOT, check=True, capture_output=True, text=True).stdout
    table = {}
    for line in out.splitlines():
        ch, l, v, t, layout = line.split()
        table[ch] = (int(l), int(v), int(t), layout)
    return dict(sorted(table.items()))


def jamo(l, v, t):
    """조합형 자모 열(U+1100 초성, U+1161 중성, U+11A8 종성)."""
    return chr(0x1100 + l) + chr(0x1161 + v) + (chr(0x11A7 + t) if t else "")


def subset(unicodes, features):
    opts = Options()
    opts.layout_features = features
    opts.name_IDs = ["*"]
    font = TTFont(SOURCE)
    s = Subsetter(opts)
    s.populate(unicodes=unicodes)
    s.subset(font)
    return font


def contour_bounds(glyphs, name):
    """글리프의 바깥 윤곽마다 bbox. 안쪽 윤곽(ㅇ·ㅁ의 구멍)은 바깥 bbox에 들어가므로 뺀다."""
    rec = DecomposingRecordingPen(glyphs)
    glyphs[name].draw(rec)
    contours, cur = [], []
    for op, args in rec.value:
        if op == "moveTo":
            cur = [args[0]]
        elif op in ("closePath", "endPath"):
            contours.append(cur)
        else:
            cur.extend(args)
    boxes = [(min(x for x, _ in c), min(y for _, y in c), max(x for x, _ in c), max(y for _, y in c)) for c in contours]
    return [b for b in boxes if not any(o != b and o[0] <= b[0] and o[1] <= b[1] and b[2] <= o[2] and b[3] <= o[3]
                                        for o in boxes)]


def union(boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def mid(a, b, what, ch):
    """앞 자모 끝 a와 뒤 자모 시작 b의 가운데. 살짝 맞닿은 것(췑의 ㅊ과 ㅜ)은 허용한다."""
    assert a < b + OVERLAP, f"{ch}: {what} 겹침 ({a:.3f} ≥ {b:.3f})"
    return (a + b) / 2


def vertical_split(ch, l, vb):
    """초성과 중성 세로 부분 사이 세로 경계. ㅓ·ㅕ 곁획이 초성 아래로 파고들면(쎼, 뭬) 긴 세로획(ㅣ)과 가른다."""
    x0 = union(vb)[0]
    if x0 <= l[2]:
        x0 = union(stems(vb))[0]
    return mid(l[2], x0, "초성·중성 세로", ch)


def stems(vb):
    return [b for b in vb if b[3] - b[1] > STEM]


def widen(cuts):
    """칸을 가르는 경계들(0 < … < 1)을 옮겨 모든 띠가 MIN_BAND 이상이 되게 한다. 모자란 띠는 양옆 띠의 여유에서 가져온다.
    안내 글자에서는 얇은 자모(곤의 ㅗ)도 사람 필체는 위치가 달라 좁은 띠로는 받을 수 없다."""
    edges = [0.0, *cuts, 1.0]
    for k in range(len(edges) - 1):
        need = MIN_BAND - (edges[k + 1] - edges[k])
        if need <= 0:
            continue
        slack = lambda j: edges[j + 1] - edges[j] - MIN_BAND if 0 <= j < len(edges) - 1 else 0.0
        before = min(slack(k - 1), max(need - slack(k + 1), need / 2))
        edges[k] -= before
        edges[k + 1] += need - before
    widths = [b - a for a, b in zip(edges, edges[1:])]
    assert min(widths) >= MIN_BAND - 1e-9, widths
    return edges[1:-1]


def partition(ch, layout, boxes):
    """자모 윤곽 bbox → 역할 구역 [L, V, (T)]. 각 구역은 사각형 목록이고 합치면 칸 전체다."""
    l, vb = union(boxes[0]), boxes[1]
    has_final = len(boxes) == 3
    if has_final:
        # 세로·섞임 배치의 긴 세로획(ㅣ)은 종성 옆까지 내려오기도 하므로(찋) 빼고 잰다.
        above = vb if layout == "horizontal" else [b for b in vb if b not in stems(vb)]
        bottom = mid(max([l[3]] + [b[3] for b in above]), union(boxes[2])[1], "종성 위", ch)

    def with_bottom(cuts):
        """가로 경계들에 종성 경계를 더해 넓힌 뒤 (경계들, 종성 경계)."""
        if not has_final:
            return widen(cuts), 1.0
        *rest, b = widen(cuts + [bottom])
        return rest, b

    if layout == "vertical":
        (x,) = widen([vertical_split(ch, l, vb)])
        _, b = with_bottom([])
        out = [[(0, 0, x, b)], [(x, 0, 1, b)]]
    elif layout == "horizontal":
        (y,), b = with_bottom([mid(l[3], union(vb)[1], "초성·중성 가로", ch)])
        out = [[(0, 0, 1, y)], [(0, y, 1, b)]]
    else:
        # 중성 조각을 초성 오른쪽 끝 기준으로 오른쪽 세로 부분(ㅏ·ㅓ·ㅣ)과 아래 가로 부분(ㅗ·ㅜ·ㅡ)으로 나눈다.
        right = [b for b in vb if (b[0] + b[2]) / 2 > l[2]]
        below = [b for b in vb if (b[0] + b[2]) / 2 <= l[2]]
        assert right and below, (ch, vb)
        (x,) = widen([vertical_split(ch, l, right)])
        (y,), b = with_bottom([mid(l[3], union(below)[1], "초성·중성 가로", ch)])
        out = [[(0, 0, x, y)], [(x, 0, 1, b), (0, y, x, b)]]
    if has_final:
        out.append([(0, b, 1, 1)])
    return out


def shape(chars):
    """음절 → [(자모 글리프 이름, 가로 위치)]와 그 글꼴. 자모 글리프는 음절 모양에 맞춘 변형이다."""
    # 완성형이 없어야 hb가 자모 열을 음절로 합치지 않는다.
    font = subset(range(0x1100, 0x1200), ["*"])
    order = font.getGlyphOrder()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "jamo.ttf"
        font.save(path)
        pieces = {}
        for ch, (l, v, t, _) in chars.items():
            shaped = json.loads(subprocess.run(
                ["hb-shape", "--output-format=json", "--no-glyph-names", str(path), jamo(l, v, t)],
                check=True, capture_output=True, text=True).stdout)
            want = 3 if t else 2
            assert len(shaped) == want and all(g["dx"] == g["dy"] == 0 for g in shaped), (ch, shaped)
            assert shaped[0]["ax"] == ADVANCE and all(g["ax"] == 0 for g in shaped[1:]), (ch, shaped)
            # 중성·종성은 폭 0 글리프라 초성의 전진폭(920) 위치에서 왼쪽으로 그려진다.
            x, pieces[ch] = 0, []
            for g in shaped:
                pieces[ch].append((order[g["g"]], x))
                x += g["ax"]
    return pieces, font.getGlyphSet()


def regions(chars, pieces, glyphs):
    """음절 → 역할 구역 [L, V, (T)](칸 좌표)."""
    shift = (UPM - ADVANCE) / 2
    return {ch: partition(ch, chars[ch][3], [[((x0 + dx + shift) / UPM, (ASCENT - y1) / UPM, (x1 + dx + shift) / UPM,
                                 (ASCENT - y0) / UPM) for x0, y0, x1, y1 in contour_bounds(glyphs, name)]
                               for name, dx in p])
            for ch, p in pieces.items()}


def write_font(pieces, glyphs):
    """목록 음절만 남긴 안내 글꼴. 음절 글리프를 역할 구역을 잰 자모 글리프 조합으로 바꾼다. Noto의 완성형 글리프는
    자모 조합형과 모양이 달라(고의 ㄱ 꼬리 길이 등) 그대로 쓰면 흐린 글자와 구역이 어긋난다."""
    font = subset([ord(c) for c in pieces], [])
    cmap, glyf, hmtx = font.getBestCmap(), font["glyf"], font["hmtx"]
    for ch, p in pieces.items():
        pen = TTGlyphPen(None)
        for name, dx in p:
            rec = DecomposingRecordingPen(glyphs)
            glyphs[name].draw(rec)
            rec.replay(TransformPen(pen, (1, 0, 0, 1, dx, 0)))
        glyph = pen.glyph()
        glyph.recalcBounds(glyf)
        glyf[cmap[ord(ch)]] = glyph
        hmtx[cmap[ord(ch)]] = (ADVANCE, glyph.xMin)
    # 수정본이므로 원본 이름과 구별한다. 예약 이름(‘Source’)은 쓰지 않는다.
    for rec in font["name"].names:
        if rec.nameID in (1, 4, 16):
            rec.string = FAMILY
        elif rec.nameID == 6:
            rec.string = FAMILY.replace(" ", "")
    FONT_OUT.parent.mkdir(parents=True, exist_ok=True)
    font.save(FONT_OUT)


def write_table(table):
    def cell(b):
        return "CellBox {{ x0: {:.3f}, y0: {:.3f}, x1: {:.3f}, y1: {:.3f} }}".format(*b)

    def role(boxes):
        return "&[" + ", ".join(cell(b) for b in boxes) + "]"

    lines = [
        "//! 생성 파일: `python3 scripts/gen_guide.py`. 직접 고치지 않는다.",
        "//! 음절마다 Noto Sans KR 안내 글자에 맞춰 칸을 초·중·종성으로 나눈 구역(음절 칸 [0,1]², y 아래). 코드포인트 순.",
        "",
        "use crate::guide::{CellBox, RoleRegions};",
        "",
        "#[rustfmt::skip]",
        f"pub(crate) static REGIONS: [(char, RoleRegions); {len(table)}] = [",
    ]
    for ch, boxes in table.items():
        t = role(boxes[2]) if len(boxes) == 3 else "&[]"
        lines.append(f"    ('{ch}', RoleRegions {{ l: {role(boxes[0])}, v: {role(boxes[1])}, t: {t} }}),")
    lines.append("];")
    TABLE_OUT.write_text("\n".join(lines) + "\n")


def write_check(table):
    cols, size = 15, 120
    rows = (len(table) + cols - 1) // cols
    img = Image.new("RGB", (cols * size, rows * size), "white")
    draw = ImageDraw.Draw(img)
    ghost = ImageFont.truetype(str(FONT_OUT), size)
    colors = [(40, 90, 255), (230, 40, 40), (30, 160, 60)]
    for k, (ch, boxes) in enumerate(table.items()):
        ox, oy = k % cols * size, k // cols * size
        # 앱과 같은 배치: 가로 가운데, 기준선은 칸 위에서 0.88.
        draw.text((ox + size / 2, oy + ASCENT / UPM * size), ch, font=ghost, fill=(190, 190, 190), anchor="ms")
        for role, color in zip(boxes, colors):
            for b in role:
                draw.rectangle(
                    [ox + b[0] * size + 2, oy + b[1] * size + 2, ox + b[2] * size - 2, oy + b[3] * size - 2],
                    outline=color, width=2)
        draw.rectangle([ox, oy, ox + size - 1, oy + size - 1], outline=(220, 220, 220))
    CHECK_OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(CHECK_OUT)


def main():
    chars = syllables()
    pieces, glyphs = shape(chars)
    table = regions(chars, pieces, glyphs)
    write_font(pieces, glyphs)
    write_table(table)
    write_check(table)
    print(f"{len(chars)}자: {FONT_OUT.relative_to(ROOT)} ({FONT_OUT.stat().st_size // 1024} KB), "
          f"{TABLE_OUT.relative_to(ROOT)}, {CHECK_OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
