"""0단계 데이터: DM 분할 어비 75종과 내용 폰트를 공개 코드 형식(hdf5)으로 만든다.

    uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' --with torch --with torchvision \
        --with h5py --with fonttools --with sconf --with tensorboardX \
        --with fire --with tqdm python ml/stage0/prepare.py

- 공개 코드(ml/vendor/dmfont/scripts/prepare_dataset.py)의 렌더링을 그대로 쓴다(A안: 글자 외곽 상자 기준).
  Pillow 10에서 없어진 getsize·getoffset 때문에 Pillow 9를 쓴다.
- 폰트 크기 맞춤(fontmaxsize)은 원래처럼 폰트의 모든 한글·ASCII 글자로 정하고,
  그림은 평가에 쓰는 2,448자만 그린다(시간 절약. 결과 그림은 같다).
- 공개 코드는 폰트 파일 이름으로 폰트를 찾으므로, kor_split.json의 이름으로 ttf/ 파일에 링크를 건다.
- 결과: ml/runs/stage0/{fonts,hdf5}/, ml/runs/stage0/kor_split_75.json
"""

import csv
import json
import re
import sys
from itertools import chain
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VENDOR = ROOT / "ml/vendor/dmfont"
sys.path.insert(0, str(VENDOR))

from scripts.prepare_dataset import FontProcessor, dump_to_hdf5  # noqa: E402
from tqdm import tqdm  # noqa: E402
from PIL import ImageFont  # noqa: E402

TTF = ROOT / "datasets/handwriting_fonts/ttf"
OUT = ROOT / "ml/runs/stage0"
CONTENT_FONT = "NanumBarunpenR.ttf"  # train.py setup_language_dependent
CONTENT_SRC = ROOT / "ml/vendor/fewshot-font-generation/data/kor/source.ttf"  # 나눔바른펜


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", re.sub(r"(-regular)?\.(ttf|otf|woff2?)$", "", name.lower()))


def link_fonts(split: dict) -> dict:
    """kor_split.json 이름 → 우리 ttf. dm_split.json과 같은 맞춤 규칙이다."""
    dm = json.loads((ROOT / "ml/splits/dm_split.json").read_text(encoding="utf-8"))
    manifest = {}
    for r in csv.DictReader((ROOT / "datasets/handwriting_fonts/manifest.csv").open(encoding="utf-8")):
        if r["use"] == "base" and r["bundle"] == "어비":
            manifest[norm(Path(r["file"]).name)] = r["style"]
    fonts_dir = OUT / "fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    meta = {}
    for key in ("train", "valid"):
        names = [f for f in split[key]["fonts"] if norm(f) in manifest]
        assert len(names) == len(dm["train" if key == "train" else "test"])
        for f in names:
            dst = fonts_dir / f
            if not dst.exists():
                dst.symlink_to(TTF / f"{manifest[norm(f)].replace('/', '__')}.ttf")
        meta[key] = {"fonts": names, "chars": split[key]["chars"]}
    content = fonts_dir / CONTENT_FONT
    if not content.exists():
        content.symlink_to(CONTENT_SRC)
    return meta


class SubsetProcessor(FontProcessor):
    def dump_font(self, path: Path, dump_dir: Path, render: set[str]) -> None:
        dump_path = dump_dir / f"{path.stem}.hdf5"
        if dump_path.exists():
            return
        font = ImageFont.truetype(str(path), self.font_size)
        codepoints = self.avail_chars(str(path), font) & self.targetcodes
        sizes = [self.get_charsize(c, font) for c in codepoints]
        fontmaxsize = max(chain(*sizes))
        images, chars = [], []
        for c in tqdm(sorted(codepoints & render), desc=path.stem, leave=False):
            img = self.render_center_no_offset(c, font, fontmaxsize, size=self.sample_size, margin=0)
            if img:
                images.append(img)
                chars.append(ord(c))
        dump_to_hdf5(dump_path, path.name, images, chars)


def main() -> None:
    split = json.loads((VENDOR / "meta/kor_split.json").read_text(encoding="utf-8"))
    meta = link_fonts(split)
    (OUT / "kor_split_75.json").write_text(json.dumps(meta, ensure_ascii=False) + "\n", encoding="utf-8")

    render = set(meta["train"]["chars"]) | set(meta["valid"]["chars"])
    dump_dir = OUT / "hdf5"
    dump_dir.mkdir(parents=True, exist_ok=True)
    proc = SubsetProcessor("kor")
    names = meta["train"]["fonts"] + meta["valid"]["fonts"] + [CONTENT_FONT]
    for name in tqdm(names):
        proc.dump_font(OUT / "fonts" / name, dump_dir, render)
    print(f"학습 {len(meta['train']['fonts'])} · 평가 {len(meta['valid']['fonts'])} · hdf5 {len(list(dump_dir.glob('*.hdf5')))}")


if __name__ == "__main__":
    main()
