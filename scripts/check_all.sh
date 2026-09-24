#!/usr/bin/env bash
# 커밋 전 전체 검사: Rust 테스트·clippy, Android JVM 테스트·빌드·lint, iOS CaptureKit 테스트·앱 빌드.
# 세 곳 모두 fixtures/store/ 기준 저장소를 열어 같은 기대값과 비교한다(교차 플랫폼 저장 호환성).
#   scripts/check_all.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export JAVA_HOME="${JAVA_HOME:-/Applications/Android Studio.app/Contents/jbr/Contents/Home}"
cd "$ROOT"

cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings

scripts/build_android_core.sh
(cd apps/android && ./gradlew testDebugUnitTest assembleDebug lintDebug)

scripts/build_ios_core.sh
(cd apps/ios/CaptureKit && swift test)
# 앱 타깃(작성 화면 UI)은 swift test에 들어가지 않아 따로 컴파일한다.
(cd apps/ios && xcodegen -q && xcodebuild -project Songeulkkol.xcodeproj -scheme Songeulkkol -destination 'generic/platform=iOS Simulator' -quiet build)

echo "check_all: 모두 통과"
