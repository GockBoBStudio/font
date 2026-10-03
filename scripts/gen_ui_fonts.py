"""UI 글꼴(Gowun Batang·Dodum, OFL)을 KS X 1001 한글 2,350자 + ASCII + 몇몇 기호로 줄여 Android `res/font`에 둔다.

원본 전체(자당 7~8MB)는 앱 크기가 커서 부분 글꼴만 번들한다. iOS도 같은 파일을 번들 자원으로 참조한다(`apps/ios/project.yml`).
라이선스 전문은 `apps/android/app/src/main/assets/guide/OFL-Gowun*.txt`(저작권 고지 포함). 부분 글꼴은 OFL의 수정본이므로 Reserved Font Name
조항을 확인했다(두 글꼴의 OFL에 `Reserved Font Name`이 이름 지정 없이 틀 문구로만 있다; 새로 받을 때 다시 확인).

    python3 scripts/gen_ui_fonts.py   # 필요: fonttools (pip install fonttools)
"""
import subprocess
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "apps/android/app/src/main/res/font"
SRC = "https://github.com/google/fonts/raw/main/ofl/{dir}/{name}.ttf"
FONTS = [
    ("gowunbatang", "GowunBatang-Regular", "gowunbatang_regular.ttf"),
    ("gowunbatang", "GowunBatang-Bold", "gowunbatang_bold.ttf"),
    ("gowundodum", "GowunDodum-Regular", "gowundodum_regular.ttf"),
]


def codepoints() -> list[int]:
    cps = [0x20 + i for i in range(0x5F)]
    for hi in range(0xB0, 0xC9):
        for lo in range(0xA1, 0xFF):
            try:
                cps.append(ord(bytes([hi, lo]).decode("euc-kr")))
            except UnicodeDecodeError:
                pass
    # 따옴표·말줄임표·가운뎃점·체크·곱셈·빼기
    cps += [0x2018, 0x2019, 0x201C, 0x201D, 0x2026, 0x00B7, 0x2039, 0x203A, 0x2713, 0x00D7, 0x2212]
    return cps


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        unicodes = Path(tmp) / "u.txt"
        unicodes.write_text("\n".join(f"{c:04X}" for c in codepoints()))
        for d, name, out in FONTS:
            full = Path(tmp) / f"{name}.ttf"
            urllib.request.urlretrieve(SRC.format(dir=d, name=name), full)
            subprocess.run(
                ["pyftsubset", str(full), f"--unicodes-file={unicodes}", "--layout-features=*", f"--output-file={OUT / out}"],
                check=True,
            )
            print("wrote", OUT / out)


if __name__ == "__main__":
    main()
