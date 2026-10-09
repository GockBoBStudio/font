"""폰에서 만든 글자(`LiteRtDmActivity`의 `dump`)를 가중치 fp32·fp16끼리, 그리고 Mac CPU fp32와 비교한다.

    adb shell run-as com.gockbobstudio.songeulkkol cat files/dm/out.bin > out_fp32.bin
    adb shell run-as com.gockbobstudio.songeulkkol cat files/dm/out_wfp16.bin > out_wfp16.bin
    uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy>=2' --with torch --with torchvision \
        --with litert-torch --with fonttools --with sconf --with tqdm --with h5py --with fire --with scikit-image \
        python ml/ondevice/compare_device.py out_fp32.bin out_wfp16.bin [더 많은 out 파일...]

- Mac 기준: 같은 `dm_input.bin`(폰에 넣은 입력)으로 `compare_fp16.Model("")`을 돌린다. 폰 GPU fp32와 Mac CPU fp32의
  차이는 앱이 이미 가진 흔들림이라, fp16과 fp32 차이를 이것과 견준다.
- 지표는 `compare_fp16`과 같다: 0–255 픽셀 차이, 128 기준 흑백이 뒤집힌 픽셀 수.
"""

import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/ondevice"))
import compare_fp16 as cf  # noqa: E402

SIZE = 128


def read_dmf1(path: Path) -> dict[str, np.ndarray]:
    b = path.read_bytes()
    assert b[:4] == b"DMF1"
    n = struct.unpack_from("<I", b, 4 + 2 + 16)[0]
    out, pos = {}, 4 + 2 + 16 + 4
    for _ in range(n):
        cp = struct.unpack_from("<I", b, pos)[0]
        out[chr(cp)] = np.frombuffer(b, np.uint8, SIZE * SIZE, pos + 4).reshape(SIZE, SIZE)
        pos += 4 + SIZE * SIZE
    return out


def host_fp32() -> dict[str, np.ndarray]:
    b = (cf.MODELS / "dm_input.bin").read_bytes()
    n, pos = struct.unpack_from("<I", b)[0], 4
    refs = {}
    for _ in range(n):
        cp = struct.unpack_from("<I", b, pos)[0]
        refs[chr(cp)] = np.frombuffer(b, np.uint8, SIZE * SIZE, pos + 4).reshape(SIZE, SIZE)
        pos += 4 + SIZE * SIZE
    pos += 16
    targets = [chr(c) for c in struct.unpack_from(f"<{struct.unpack_from('<I', b, pos)[0]}I", b, pos + 4)]
    m = cf.Model("", 8)
    imgs = m.decode(*m.encode(refs), targets)
    return dict(zip(targets, imgs))


def compare(name: str, a: dict, b: dict) -> str:
    chars = sorted(a.keys() & b.keys())
    x = np.stack([a[c] for c in chars]).astype(np.int16)
    y = np.stack([b[c] for c in chars]).astype(np.int16)
    d = np.abs(x - y)
    flips = ((x < 128) != (y < 128)).sum((1, 2))
    return (f"{name}: {len(chars)}자, 평균 차이 {d.mean():.4f}, 최대 {d.max()}, 값이 바뀐 픽셀 {(d > 0).mean():.3%}, "
            f"뒤집힌 글자 {(flips > 0).mean():.1%}(5px 이상 {(flips >= 5).sum()}개), 뒤집힘 평균 {flips.mean():.2f}px·최대 {flips.max()}px")


def main() -> None:
    runs = {Path(p).stem: read_dmf1(Path(p)) for p in sys.argv[1:]}
    host = host_fp32()
    names = sorted(runs)
    for n in names:
        print(compare(f"폰 {n} vs Mac fp32", runs[n], host))
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            print(compare(f"폰 {a} vs 폰 {b}", runs[a], runs[b]))


if __name__ == "__main__":
    main()
