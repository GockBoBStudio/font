#!/usr/bin/env bash
# debug 빌드 기기에서 손글씨 실험 저장소(files/experiment)를 가져온다. JAMO_PIPELINE 「손글씨 실험 절차」.
#   scripts/pull_android_store.sh [출력 폴더]   (기본 target/handwriting, 버전 관리 제외)
# 기기가 여럿 연결돼 있으면 ANDROID_SERIAL로 고른다.
# 손글씨 원본이 들어 있으므로 저장소에 커밋하지 않는다. 가져오기 전에 앱에서 작성 화면을 닫아 저장을 마친다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$ROOT/target/handwriting}"
PACKAGE=app.songeulkkol

rm -rf "$OUT/experiment"
mkdir -p "$OUT"
# run-as는 debug 빌드에서만 된다. exec-out이라 tar 바이트가 줄바꿈 변환 없이 온다.
adb exec-out run-as "$PACKAGE" tar -C files -cf - experiment | tar -C "$OUT" -xf -
test -f "$OUT/experiment/store.sqlite3" || { echo "저장소 없음: 실험 목록을 먼저 작성한다" >&2; exit 1; }
echo "cargo run -p font_core --example handwriting_report -- \"$OUT/experiment\" experiment"
