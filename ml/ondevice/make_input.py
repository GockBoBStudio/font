"""기기 시험 입력(`dm_input.bin`)을 만든다. 참고 글자 렌더링(공개 코드 방식)과 좌표 변환은 아직 기기로 옮기지 않아 Mac에서 한다.

    uv run --no-project -p 3.11 --with 'pillow<10' --with 'numpy<1.24' --with torch --with torchvision --with fonttools \
        --with sconf --with tqdm --with h5py --with fire python ml/ondevice/make_input.py target/handwriting/ai36.ttf
    adb push ml/runs/ondevice/{dm_encoder.onnx,dm_decoder.onnx,dm_input.bin} /data/local/tmp/
    adb shell run-as com.gockbobstudio.songeulkkol sh -c "mkdir -p files/dm && cp /data/local/tmp/dm_* files/dm/"

형식(little-endian): 참고 수 u32, 참고마다 코드 포인트 u32 + 128×128 u8(0 검정), 변환 f32×4(`dmfont_server.geometry`),
만들 글자 수 u32, 코드 포인트 u32들(참고가 덮는 KS X 1001 전부).
"""

import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml/server"))
import dmfont_server as server  # noqa: E402

dm = server.dm


def main():
    ttf = Path(sys.argv[1]).read_bytes()
    refs = dm.render(ttf)
    chars = sorted(refs)
    covered = set().union(*(dm.comps(c) for c in chars))
    targets = [c for c in server.KS if dm.comps(c) <= covered]
    out = bytearray(struct.pack("<I", len(chars)))
    for c in chars:
        out += struct.pack("<I", ord(c)) + np.asarray(refs[c], dtype=np.uint8).tobytes()
    out += struct.pack("<4f", *server.geometry(ttf, chars))
    out += struct.pack("<I", len(targets)) + b"".join(struct.pack("<I", ord(c)) for c in targets)
    path = ROOT / "ml/runs/ondevice/dm_input.bin"
    path.write_bytes(bytes(out))
    print(f"참고 {len(chars)}자, 만들 글자 {len(targets)}자 → {path}")


if __name__ == "__main__":
    main()
