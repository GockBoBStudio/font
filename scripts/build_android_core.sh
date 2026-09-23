#!/usr/bin/env bash
# Rust 코어 → Android jniLibs + Kotlin 바인딩.
#   scripts/build_android_core.sh [--release]
# 출력: apps/android/app/src/generated/{jniLibs,kotlin} (버전 관리 제외)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/apps/android/app/src/generated"
NDK_VERSION="28.2.13676358"   # apps/android/app/build.gradle.kts의 ndkVersion과 맞춘다
PROFILE=debug
CARGO_FLAGS=()
if [[ "${1:-}" == "--release" ]]; then
    PROFILE=release
    CARGO_FLAGS=(--release)
fi

export ANDROID_NDK_HOME="${ANDROID_NDK_HOME:-$HOME/Library/Android/sdk/ndk/$NDK_VERSION}"
cd "$ROOT"

rm -rf "$APP/jniLibs" "$APP/kotlin"
# arm64-v8a: 실기기, x86_64: 에뮬레이터(스모크 확인용. 성능 판정에 쓰지 않는다)
cargo ndk -t arm64-v8a -t x86_64 -P 29 -o "$APP/jniLibs" \
    build -p mobile_bridge --lib ${CARGO_FLAGS[@]+"${CARGO_FLAGS[@]}"}

# 바인딩은 호스트 빌드 라이브러리의 메타데이터로 생성한다.
cargo build -p mobile_bridge --lib ${CARGO_FLAGS[@]+"${CARGO_FLAGS[@]}"}
cargo run -q -p mobile_bridge --features bindgen --bin uniffi-bindgen -- generate \
    --library "target/$PROFILE/libmobile_bridge.dylib" \
    --language kotlin --no-format --out-dir "$APP/kotlin"

echo "Android core ($PROFILE) → $APP"
