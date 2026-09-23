#!/usr/bin/env bash
# Rust 코어 → iOS XCFramework + Swift 바인딩.
# macOS 슬라이스는 CaptureKit 패키지를 이 Mac에서 `swift test`로 검증하기 위한 것이다.
#   scripts/build_ios_core.sh [--release]
# 출력: apps/ios/CaptureKit/Generated/{MobileBridge.xcframework,Swift} (버전 관리 제외)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/apps/ios/CaptureKit/Generated"
PROFILE=debug
CARGO_FLAGS=()
if [[ "${1:-}" == "--release" ]]; then
    PROFILE=release
    CARGO_FLAGS=(--release)
fi
TARGETS=(aarch64-apple-ios aarch64-apple-ios-sim aarch64-apple-darwin)
export IPHONEOS_DEPLOYMENT_TARGET=17.0
export MACOSX_DEPLOYMENT_TARGET=14.0

cd "$ROOT"
for t in "${TARGETS[@]}"; do
    cargo build -p mobile_bridge --lib --target "$t" ${CARGO_FLAGS[@]+"${CARGO_FLAGS[@]}"}
done

# 바인딩은 호스트 빌드 라이브러리의 메타데이터로 생성한다.
cargo build -p mobile_bridge --lib ${CARGO_FLAGS[@]+"${CARGO_FLAGS[@]}"}
BINDINGS="$(mktemp -d)"
trap 'rm -rf "$BINDINGS"' EXIT
cargo run -q -p mobile_bridge --features bindgen --bin uniffi-bindgen -- generate \
    --library "target/$PROFILE/libmobile_bridge.dylib" \
    --language swift --out-dir "$BINDINGS"

# 모든 UniFFI 모듈의 C 헤더를 한 XCFramework에 넣는다(정적 라이브러리는 mobile_bridge 하나).
HEADERS="$BINDINGS/headers"
mkdir -p "$HEADERS"
cp "$BINDINGS"/*.h "$HEADERS/"
cat "$BINDINGS"/*.modulemap > "$HEADERS/module.modulemap"

rm -rf "$OUT/MobileBridge.xcframework" "$OUT/Swift"
mkdir -p "$OUT/Swift"
xcodebuild -create-xcframework \
    -library "target/aarch64-apple-ios/$PROFILE/libmobile_bridge.a" -headers "$HEADERS" \
    -library "target/aarch64-apple-ios-sim/$PROFILE/libmobile_bridge.a" -headers "$HEADERS" \
    -library "target/aarch64-apple-darwin/$PROFILE/libmobile_bridge.a" -headers "$HEADERS" \
    -output "$OUT/MobileBridge.xcframework" >/dev/null
cp "$BINDINGS"/*.swift "$OUT/Swift/"

echo "iOS core ($PROFILE) → $OUT"
