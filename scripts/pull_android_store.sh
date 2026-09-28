#!/usr/bin/env bash
# debug 빌드 기기에서 손글씨 저장소를 가져온다. JAMO_PIPELINE 「손글씨 실험 절차」.
#   scripts/pull_android_store.sh [출력 폴더] [저장소 폴더]   (기본 target/handwriting, experiment)
# 저장소 폴더: experiment(실험 목록, 프로젝트 id experiment), ai(AI 참고 36자, 프로젝트 id ai36), projects(규칙 기반 119자, prototype).
# 기기가 여럿 연결돼 있으면 ANDROID_SERIAL로 고른다.
# 손글씨 원본이 들어 있으므로 저장소에 커밋하지 않는다. 가져오기 전에 앱에서 작성 화면을 닫아 저장을 마친다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$ROOT/target/handwriting}"
STORE="${2:-experiment}"
PACKAGE=app.songeulkkol

rm -rf "${OUT:?}/$STORE"
mkdir -p "$OUT"
# run-as는 debug 빌드에서만 된다. exec-out이라 tar 바이트가 줄바꿈 변환 없이 온다.
adb exec-out run-as "$PACKAGE" tar -C files -cf - "$STORE" | tar -C "$OUT" -xf -
test -f "$OUT/$STORE/store.sqlite3" || { echo "저장소 없음: 그 목록을 먼저 작성한다" >&2; exit 1; }
if [[ "$STORE" == experiment ]]; then
    echo "cargo run -p font_core --example handwriting_report -- \"$OUT/experiment\" experiment"
fi
