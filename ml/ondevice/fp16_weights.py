"""LiteRT 모델의 가중치만 fp16으로 저장한다(계산은 fp32, ML_PLAN 「기기 안 생성」).

    uv run --no-project -p 3.11 --with 'numpy>=2' --with ai-edge-quantizer python ml/ondevice/fp16_weights.py

- 입력: 인자로 준 이름(기본 `dm_encoder`, `dm_decoder_b32`)의 `ml/runs/ondevice/<이름>.tflite`. 앱에는 `dm_encoder dm_decoder_b32_f16`.
- 출력: 같은 폴더에 `*_wfp16.tflite`. 합성곱·전결합·전치 합성곱의 가중치를 fp16 상수로 바꾸고 앞에 DEQUANTIZE를 둔다.
  런타임은 모델을 열 때 fp32로 되돌린다. 앱은 fp16 계산용 디코더(`export_litert.py --fp16-safe`)의 가중치 fp16 판을 쓴다.
"""

import sys
from pathlib import Path

from ai_edge_quantizer import qtyping, quantizer

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "ml/runs/ondevice"
OPS = ("FULLY_CONNECTED", "CONV_2D", "DEPTHWISE_CONV_2D", "CONV_2D_TRANSPOSE")


def convert(src: Path) -> Path:
    q = quantizer.Quantizer(str(src))
    for op in OPS:
        q.add_weight_only_config(".*", qtyping.TFLOperationName[op], 16, algorithm_key="float_casting")
    dst = src.with_name(src.stem + "_wfp16.tflite")
    dst.write_bytes(q.quantize().quantized_model)
    print(f"{src.name} {src.stat().st_size / 1e6:.1f} MB → {dst.name} {dst.stat().st_size / 1e6:.1f} MB")
    return dst


if __name__ == "__main__":
    for name in sys.argv[1:] or ("dm_encoder", "dm_decoder_b32"):
        convert(OUT / f"{name}.tflite")
