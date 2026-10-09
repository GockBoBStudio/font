#!/usr/bin/env bash
# 기기 안 AI 생성 모델(공개 DM-Font, LiteRT) → Android assets. 약 96MB라 버전 관리에서 빼고 빌드 전에 복사한다.
#   scripts/bundle_dm_models.sh
# 모델 만들기(ml/runs/ondevice/, 명령의 uv 의존성은 각 파일 머리 참고):
#   python ml/ondevice/export_onnx.py                     # check_mem.npy 등 확인 입력
#   python ml/ondevice/export_litert.py                   # dm_encoder.tflite, persistent.bin
#   python ml/ondevice/export_litert.py --fp16-safe       # dm_decoder_b32_f16.tflite(GPU fp16 계산용)
#   python ml/ondevice/fp16_weights.py dm_encoder dm_decoder_b32_f16   # 가중치 fp16 저장본(*_wfp16.tflite)
#   python ml/ondevice/export_seg_litert.py               # seg_unet.tflite(분할 모델, 조각 품질 판정용, CPU fp32)
# 출력: apps/android/app/src/main/assets/dm/ (버전 관리 제외). 앱은 `DmFontGenerator`로 읽는다.
# FILES를 바꾸면 apps/android/app/build.gradle.kts의 bundleRelease 모델 확인 목록도 바꾼다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/ml/runs/ondevice"
DST="$ROOT/apps/android/app/src/main/assets/dm"
FILES=(dm_encoder_wfp16.tflite dm_decoder_b32_f16_wfp16.tflite persistent.bin seg_unet.tflite)

for f in "${FILES[@]}"; do
    [[ -f "$SRC/$f" ]] || { echo "없음: $SRC/$f (머리의 명령으로 만든다)" >&2; exit 1; }
done
mkdir -p "$DST"
for f in "${FILES[@]}"; do cp "$SRC/$f" "$DST/$f"; done
du -ch "${FILES[@]/#/$DST/}" | tail -1 | sed "s|total|합계 → $DST|"
