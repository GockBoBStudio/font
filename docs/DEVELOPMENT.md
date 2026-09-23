# 개발 환경과 코드 구조

상태: 2026-09-23 골격. [TODO.md 「구현 단위와 진행 순서」](../TODO.md#구현-단위와-진행-순서)의 단위를 빌드 가능한 형태로 만들었다. 기능은 TODO 1단계부터 채운다.

## 구조

```text
crates/ink_contract    획·명령 계약(단일 원천). serde 저장 형식 + UniFFI 타입 + JSON Schema 골든
crates/font_core       jamo(분해·배치) · coverage(슬롯·표본 목록) · outline(자리표시) · ttf(write-fonts 후보)
crates/project_store   SQLite 트랜잭션 저장, 리비전·request_id 검사, 원자적 파일 게시
crates/mobile_bridge   Swift/Kotlin용 UniFFI 바인딩 (staticlib/cdylib)
fixtures/jamo          Python 오라클(scripts/build_sample_list.py)로 만든 골든 데이터
fixtures/ink           합성 획 명령 (실제 손글씨 아님)
apps/ios               XcodeGen + UIKit 호스트, PencilKit 작성 화면
apps/android           Gradle + 네이티브 호스트, Ink API 작성 Activity
apps/shared_ui         Flutter 관문 대기 (미연결)
benchmarks/ink         실기기 입력 지연 기록 템플릿
```

## 준비물

- Rust stable, 타깃 `aarch64-apple-ios aarch64-apple-ios-sim aarch64-linux-android x86_64-linux-android`
- `cargo install cargo-ndk`, Android NDK 28.2.13676358, JDK 17–21(Android Studio 내장 JBR)
- Xcode, `brew install xcodegen`
- UniFFI 바인딩 생성기는 `mobile_bridge`의 bin 타깃이라 따로 설치하지 않는다.

## 명령

```sh
cargo test --workspace                          # 계약·골든·저장·TTF 테스트
python3 scripts/gen_jamo_fixtures.py            # 오라클 변경 시 골든 재생성
python3 scripts/gen_ink_fixtures.py             # 합성 획 fixture 재생성
UPDATE_GOLDEN=1 cargo test -p ink_contract      # 계약 변경 시 JSON Schema 골든 갱신 (SCHEMA_VERSION 검토)

scripts/build_ios_core.sh [--release]           # → apps/ios/Generated/
(cd apps/ios && xcodegen)                       # → Songeulkkol.xcodeproj

scripts/build_android_core.sh [--release]       # → apps/android/app/src/generated/
(cd apps/android && ./gradlew assembleDebug)
```

앱의 "스모크" 버튼은 Rust가 만든 TTF(가 = 사각형)를 앱 안에서 렌더링해 네이티브→FFI→TTF 경로를 확인한다.

## 골격 단계의 결정

골격을 만들며 정한 사항이다. **잠정**은 실측·정책 검토 뒤 다시 정하며, 확정할 항목은 [TODO.md 1단계](../TODO.md#1단계--최소-프로토타입)에서 추적한다.

| 항목 | 현재 값 | 이유 | 상태 |
|---|---|---|---|
| 계약 단일 원천 | Rust 타입(`ink_contract`) + UniFFI, JSON Schema는 골든 파일로 산출 | FFI 타입과 저장 형식을 한 곳에서 관리 | 확정 |
| 취소된 획 | 명령으로 만들지 않고 어댑터가 버림. 기준 fixture 없음 | 취소 획이 저장소에 들어오지 않게 계약 단계에서 차단 | 확정 |
| 네이티브 원본 저장 | `strokes.native_original`이 `files/`의 원본 파일을 참조. 고아 파일 정리는 모든 참조 테이블을 합쳐 판단 | 공통 획과 플랫폼 고유 원본을 함께 보존(TODO 계약) | 확정 |
| Android 자동 백업 | `allowBackup="false"` | README 정책상 백업 포함 여부를 명시적으로 정해야 하며, 정하기 전에는 손글씨 원본이 기기 밖으로 나가지 않는 쪽을 택함 | 잠정. iOS는 아직 기본값(백업 포함)이라 두 플랫폼이 다름 |
| 최소 OS | Android `minSdk 29`, iOS 17.0 | 개발 편의 기준의 임시값 | 잠정. 지원 기기 후보 실측 후 확정 |
| iOS 기기군 | iPad 전용(`TARGETED_DEVICE_FAMILY = 2`) | 1차 타깃이 Apple Pencil 사용자 | 잠정. iPhone 지원은 후속 판단 |
| iOS 시뮬레이터 아키텍처 | arm64만 빌드(x86_64 제외) | Rust 코어를 arm64 시뮬레이터용으로만 빌드. Apple Silicon 개발 환경 전제 | 잠정. Intel Mac·CI 필요 시 타깃 추가 |
| `androidx.core:core-ktx` | 1.18.0 고정 | 1.19.0은 compileSdk 37을 요구 | 잠정. SDK 37 도입 시 갱신 |
| Android 빌드 JDK | Android Studio 내장 JBR(21) | 시스템 JDK 26은 AGP 호환 미확인 | 개발 환경 기준 |
| 생성 엔진 | `write-fonts` 0.53, `font_core::ttf` 경계 뒤에서만 사용 | 교체 가능하게 격리 | 후보 유지(TODO 기술 검증) |
| 윤곽 생성 | 상수 두께 선분 사각형(자리표시) | FFI→TTF 경로 확인용 | 1단계에서 교체 |
| Rust 서식 | `rustfmt.toml` 한 줄 120자 | 기존 코드 밀도 유지 | 확정 |
| 생성물 버전 관리 | Rust `target/`, 생성 바인딩·jniLibs, xcframework, xcodeproj, Info.plist 제외 | 스크립트·XcodeGen으로 재생성 가능 | 확정 |

## 규칙

- 계약 필드를 바꾸면 JSON Schema 골든 테스트가 실패한다. 저장 의미가 바뀌면 `SCHEMA_VERSION`을 올리고 `project_store` 마이그레이션을 추가한다.
- 코어 호출은 메인 스레드·입력 콜백에서 하지 않는다. 저장은 직렬 큐, 생성은 별도 작업 큐에서 부른다.
- 입력 성능 판정은 실기기 release 빌드로만 한다.
