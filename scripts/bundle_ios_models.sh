#!/usr/bin/env bash
# 기기 안 AI 생성 모델(공개 DM-Font, Core ML) → iOS 앱 폴더. 약 110MB라 버전 관리에서 빼고 빌드 전에 복사한다.
# 순서: 이 스크립트 → `(cd apps/ios && xcodegen)`. xcodegen을 먼저 돌리면 Models가 없는 프로젝트가 만들어진다.
# 모델 만들기(ml/runs/ondevice/, 명령의 uv 의존성은 각 파일 머리 참고):
#   python ml/ondevice/export_onnx.py          # check_mem.npy 등 확인 입력(export_coreml.py가 읽는다)
#   python ml/ondevice/export_litert.py        # persistent.bin
#   python ml/ondevice/export_coreml.py        # DmEncoder32(fp32) + DmDecoderPlain(fp16)
#   python ml/ondevice/export_seg_coreml.py    # SegUnet(분할 모델)
# 출력: apps/ios/Songeulkkol/Models/ (버전 관리 제외). 앱은 `DmFontGenerator`·`SegModel`로 읽는다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/ml/runs/ondevice"
DST="$ROOT/apps/ios/Songeulkkol/Models"
MODELS=(DmEncoder32.mlpackage DmDecoderPlain.mlpackage SegUnet.mlpackage)

for m in "${MODELS[@]}"; do
    [[ -d "$SRC/coreml/$m" ]] || { echo "없음: $SRC/coreml/$m (머리의 명령으로 만든다)" >&2; exit 1; }
done
[[ -f "$SRC/persistent.bin" ]] || { echo "없음: $SRC/persistent.bin" >&2; exit 1; }
# 복사가 중간에 실패해도 이전 Models가 빈 폴더로 남지 않게 임시 폴더에 복사한 뒤 바꾼다.
TMP="$DST.tmp"
rm -rf "$TMP"
mkdir -p "$TMP"
for m in "${MODELS[@]}"; do cp -R "$SRC/coreml/$m" "$TMP/$m"; done
cp "$SRC/persistent.bin" "$TMP/persistent.bin"
rm -rf "$DST"
mv "$TMP" "$DST"
du -sh "$DST" | sed "s|$ROOT/||"
