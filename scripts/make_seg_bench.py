"""기기 분할 실측 입력을 만든다(`SegBenchActivity`). 사용자 폰트 슬롯 데이터(`pq_slot_data.py`, git 제외)의 AI 음절 이미지로
서버 응답과 같은 `DMF1` 묶음을 만들고, PyTorch 분할 결과를 기기 출력과 같은 비트 형식(역할 3개 이어 붙임, little 비트 순서)으로 적는다.

    uv run --no-project -p 3.11 --with numpy python3 scripts/make_seg_bench.py [out_dir]
    adb push <out_dir>/resp.bin <out_dir>/ref.bin /sdcard/Android/data/com.gockbobstudio.songeulkkol/files/seg/
"""
import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
d = np.load(ROOT / "ml/runs/piece_quality/slot_data/user__ai36.npz")
out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "target/seg_bench"
out.mkdir(parents=True, exist_ok=True)
chars, syl, pred = d["chars"], d["syl"], d["pred"]
resp = bytearray(b"DMF1" + struct.pack("<H", 128) + struct.pack("<4f", 0.0, 900.0, 7.0, 7.0) + struct.pack("<I", len(chars)))
ref = bytearray(struct.pack("<I", len(chars)))
for i, ch in enumerate(chars):
    cp = ord(ch)
    resp += struct.pack("<I", cp) + syl[i].tobytes()
    bits = np.concatenate([np.packbits(np.unpackbits(pred[i, r])[:128 * 128], bitorder="little") for r in range(3)])
    ref += struct.pack("<I", cp) + bits.tobytes()
(out / "resp.bin").write_bytes(bytes(resp))
(out / "ref.bin").write_bytes(bytes(ref))
print(f"음절 {len(chars)}자 → {out} (resp {len(resp) / 1e6:.1f}MB, ref {len(ref) / 1e6:.1f}MB)")
