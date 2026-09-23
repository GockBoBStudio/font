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
apps/ios/CaptureKit    작성 화면의 UI 없는 로직(획 변환·역할 상태·저장 큐) + Rust 바인딩. macOS에서 swift test
apps/android           Gradle + 네이티브 호스트, Ink API 작성 Activity
apps/shared_ui         Flutter 관문 대기 (미연결)
benchmarks/ink         실기기 입력 지연 기록 템플릿
```

## 준비물

- Rust stable, 타깃 `aarch64-apple-ios aarch64-apple-ios-sim aarch64-apple-darwin aarch64-linux-android x86_64-linux-android`
- `cargo install cargo-ndk`, Android NDK 28.2.13676358, JDK 17–21(Android Studio 내장 JBR)
- Xcode, `brew install xcodegen`
- UniFFI 바인딩 생성기는 `mobile_bridge`의 bin 타깃이라 따로 설치하지 않는다.

## 명령

```sh
cargo test --workspace                          # 계약·골든·저장·TTF 테스트
python3 scripts/gen_jamo_fixtures.py            # 오라클 변경 시 골든 재생성
python3 scripts/gen_ink_fixtures.py             # 합성 획 fixture 재생성
UPDATE_GOLDEN=1 cargo test -p ink_contract      # 계약 변경 시 JSON Schema 골든 갱신 (SCHEMA_VERSION 검토)

scripts/build_ios_core.sh [--release]           # → apps/ios/CaptureKit/Generated/ (iOS·시뮬레이터·macOS 슬라이스)
(cd apps/ios/CaptureKit && swift test)          # 획 변환·역할 상태·저장 큐 (실제 Rust 저장소 통합 포함)
(cd apps/ios && xcodegen)                       # → Songeulkkol.xcodeproj

scripts/build_android_core.sh [--release]       # → apps/android/app/src/generated/
(cd apps/android && ./gradlew assembleDebug)
```

iPad 실기기 실행은 `apps/ios/Local.xcconfig`에 `DEVELOPMENT_TEAM = <팀 ID>`를 적고 Xcode에서 한다.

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
| iOS 획 ID | 앱이 `{sampleId}-{UUID}`로 생성 | `PKStroke.strokeID`는 iOS 27 이상 전용 | 확정 |
| iOS 획 샘플 | `PKStrokePath` 제어점, `stroke.transform` 적용한 캔버스 좌표. 보간점 없음 | 가공된 경로를 그대로 기록하고 출처를 `pencilKitStrokePath`로 표시 | 확정. 브러시 재현 비교는 윤곽 단계에서 |
| iOS 필압 정규화 | `force / (480/115.2)`, 0..1 제한. 모든 점이 0이면 없음 | Apple Pencil `maximumPossibleForce` 기준 | 잠정. 실기기 force 최댓값으로 보정 |
| PencilKit 값 정밀도 | 시간·각도 오차 ~1e-4 | PencilKit 내부 저장 정밀도. 테스트 허용치에 반영 | 관찰 |
| 실행 취소 | 작성 화면이 소유. PencilKit `undoManager` 비활성, 되돌리기는 현재 역할의 마지막 획 | 네이티브 실행 취소와 공통 이력이 어긋나지 않게 | 확정. 세 손가락 제스처 차단은 실기기 확인 필요 |
| 저장 큐·세션 수명 | `CaptureProject`(SceneDelegate 소유)에서 프로젝트당 한 번 연다. 화면은 주입받아 쓴다 | 화면을 다시 열 때 배타 잠금 충돌·세션 상태 초기화 방지 | 확정 |
| 작성 화면 재진입 | 앱 실행 후 처음 한 번 저장소의 `resume_state`로 세션(역할별 활성 획, 표본별 다음 순서)을 복원하고 첫 미완료 표본·역할로 이동. 다음 순서는 실행 취소·재작성된 획까지 포함해 저장소가 계산 | 순서 번호 충돌과 보이지 않는 활성 획 방지. Android도 같은 저장소 계산을 씀 | 확정 |
| 표본 다시 그리기 | 쓴 획이 있는 표본만 `sample_strokes`(표본 인덱스, 원본 참조 함께 조회)로 읽고, 원본 디코딩·`PKStroke` 복원은 저장 큐에서 끝낸 뒤 메인 스레드에 넘김 | 표본 전환마다 프로젝트 전체를 읽거나 메인 스레드에서 디코딩하지 않음 | 확정 |
| 캔버스 복원 원천 | 네이티브 원본 우선, 없으면 공통 획에서 `PKStroke` 재구성. 저장 당시 칸 → 현재 칸으로 옮김 | 플랫폼 고유 데이터 없이도 복구(TODO). 화면 크기·회전 변화 대응 | 확정 |
| 저장 큐 오류 처리 | 명령은 순서대로 커밋하고, 실패한 명령과 이후 명령은 대기열에 유지해 다음 `enqueue`·`flush` 때 재시도. 원본 첨부 실패는 별도 목록에서 매번 재시도하며 명령 대기열을 막지 않음. 저장소 열기 실패도 다음 시도에 재시도. 리비전 불일치는 현재 리비전으로 1회 재시도 | 실제 획·원본을 버리지 않음(TODO) | 확정 |
| 읽기와 대기 명령 | 커밋되지 않은 명령이 남아 있으면 `load*`는 실패. 작성 화면은 빈 캔버스에 입력을 받지 않고 1초 뒤 다시 그림. 복원 실패 시 "다시 시도" 알림 | 화면에 없는 획을 세션이 활성으로 보는 상태 방지 | 확정 |
| 다시 그리기 시점 | 복원·표본 전환 후 다음 레이아웃(`viewDidLayoutSubviews`)에서 칸 크기가 정해진 뒤 실행 | 레이아웃 전 칸 크기 0으로 좌표 변환이 무한대가 되는 문제 방지 | 확정 |
| 읽을 수 없는 원본 | 표본 조회에서 원본 읽기 오류는 없음으로 보고 공통 획으로 복구 | 원본 하나 때문에 표본 전체를 다시 그리지 못하는 문제 방지 | 확정 |
| 저장 재시도 시점 | 작성 화면을 떠날 때, 백그라운드 진입 시(`beginBackgroundTask`로 시간 확보) | 마지막 획 유실 방지 | 확정. 강제 종료 시 메모리 대기열은 사라지며 커밋된 획만 남음 |
| Rust 서식 | `rustfmt.toml` 한 줄 120자 | 기존 코드 밀도 유지 | 확정 |
| 생성물 버전 관리 | Rust `target/`, 생성 바인딩·jniLibs, xcframework, xcodeproj, Info.plist 제외 | 스크립트·XcodeGen으로 재생성 가능 | 확정 |

## 규칙

- 계약 필드를 바꾸면 JSON Schema 골든 테스트가 실패한다. 저장 의미가 바뀌면 `SCHEMA_VERSION`을 올리고 `project_store` 마이그레이션을 추가한다.
- 코어 호출은 메인 스레드·입력 콜백에서 하지 않는다. 저장은 직렬 큐, 생성은 별도 작업 큐에서 부른다.
- 입력 성능 판정은 실기기 release 빌드로만 한다.
