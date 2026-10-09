# 개발 환경과 코드 구조

상태(2026-10-02): Android는 작성(한 번 입력 + 경계 막대) → 기기 안 AI 생성 → 조각 조합(11,172자) → 미리보기가 실기기(SM-S937N)에서 이어진다. 기본 AI 경로는 최소 201자 생성 → 검수 화면(`ReviewActivity`) → 다시쓰기 → 폰트다(2026-10-02, 실기기 확인, 최종 로직. [ML_PLAN 「검수 방식」](ML_PLAN.md)). 내보낸 TTF는 사용자가 눈으로 확인했다(외부 문서 앱 사용과 `ots-sanitize` 검사는 하지 않았다). iOS는 iPad Air(M2) 실기기에서 Core ML로 11,172자를 18.7초에 만들고, 생성 진행·검수·글자 다시 쓰기·보상형 광고까지 붙었다(광고·고치기 화면 동작은 확인 전). 골격은 2026-09-23에 아래 「구현 아키텍처」의 단위로 만들었다.

## 구조

```text
crates/ink_contract    획·명령 계약(단일 원천). serde 저장 형식 + UniFFI 타입 + JSON Schema 골든
crates/font_core       jamo(분해·배치) · coverage(슬롯·표본 목록) · segment(자동 분리) · split(AI 음절 이미지에서 자모 조각 떼기) · outline(획 윤곽) · glyphs·ttf(조합·TTF)
                       ai_font(AI 이미지 → 윤곽·TTF) · dm_input(AI 입력: 참고 렌더링·좌표 변환) · trace · evaluate
crates/project_store   SQLite 트랜잭션 저장, 리비전·request_id 검사, 원자적 파일 게시
crates/mobile_bridge   Swift/Kotlin용 UniFFI 바인딩 (staticlib/cdylib)
fixtures/jamo          Python 오라클(scripts/build_sample_list.py)로 만든 골든 데이터
fixtures/ink           합성 획 명령 (실제 손글씨 아님)
apps/ios               XcodeGen + UIKit 호스트, PencilKit 작성 화면
apps/ios/CaptureKit    작성 화면의 UI 없는 로직(획 변환·역할 상태·저장 큐) + Rust 바인딩. macOS에서 swift test
apps/android           Gradle + 네이티브 호스트, Ink API 작성 Activity, 기기 안 AI 생성(DmFontGenerator, LiteRT). 작성 로직(capture/)은 iOS CaptureKit을 옮긴 것이며 호스트 JVM에서 테스트
ml/                    AI(DM-Font) 실험·변환. ondevice/(LiteRT 변환·비교), handwriting/(조각 방식), server/(옛 비교 서버. 앱은 부르지 않고 입력 변환 `geometry`를 ML 스크립트가 가져다 씀). ML_PLAN 참고
apps/shared_ui         Flutter 모듈 예정 (4단계, 미연결)
benchmarks/ink         실기기 입력 지연 기록 템플릿
```

## 준비물

- Rust stable, 타깃 `aarch64-apple-ios aarch64-apple-ios-sim aarch64-apple-darwin aarch64-linux-android x86_64-linux-android`
- `cargo install cargo-ndk`, Android NDK 28.2.13676358, JDK 17–21(Android Studio 내장 JBR)
- Xcode, `brew install xcodegen`
- UniFFI 바인딩 생성기는 `mobile_bridge`의 bin 타깃이라 따로 설치하지 않는다.

## 명령

```sh
scripts/check_all.sh                            # 아래 검사 전부(Rust·Android·iOS). 커밋 전에 실행
cargo test --workspace                          # 계약·골든·저장·TTF 테스트
python3 scripts/gen_jamo_fixtures.py            # 오라클 변경 시 골든 재생성
python3 scripts/gen_ink_fixtures.py             # 합성 획 fixture 재생성
python3 scripts/gen_guide.py                    # 흐린 안내 글꼴·역할 구역 재생성(작성 목록이 바뀌면)
python3 scripts/gen_role_table.py               # 떼기용 11,172자 역할 구역 표(role_table.bin) 재생성. 몇 분 걸림
UPDATE_GOLDEN=1 cargo test -p ink_contract      # 계약 변경 시 JSON Schema 골든 갱신 (SCHEMA_VERSION 검토)
cargo run -p font_core --example gen_fixture_font -- target/fixture.ttf   # 7자 fixture 획 → TTF
scripts/pull_android_store.sh [출력] [ai|projects]   # debug 기기의 손글씨 저장소 → target/handwriting/
cargo run -p mobile_bridge --example make_store_fixture   # 교차 플랫폼 기준 저장소 재생성(저장 형식 변경 시에만)
swift scripts/check_font_coretext.swift target/fixture.ttf 가고과각국곽값 # macOS CoreText 글리프·bbox 확인

cargo run -p font_core --example export_written -- <저장소> <프로젝트> out.ttf      # 쓴 음절을 쓴 그대로 TTF(AI 생성 요청 본문과 같음)
cargo run -p font_core --example build_ai_font -- <DMF1 이미지 묶음> out.ttf      # AI 글자 이미지 → TTF(앱과 같은 경로)
cargo run --release -p font_core --example dm_input -- in.ttf out.bin          # 쓴 글자 TTF → AI 입력(앱 `dmInput`과 같음)
scripts/bundle_dm_models.sh                    # AI 모델(ml/runs/ondevice) → apps/android/app/src/main/assets/dm/ (빌드 전)

scripts/build_ios_core.sh [--release]           # → apps/ios/CaptureKit/Generated/ (iOS·시뮬레이터·macOS 슬라이스)
(cd apps/ios/CaptureKit && swift test)          # 획 변환·역할 상태·저장 큐 (실제 Rust 저장소 통합 포함)
(cd apps/ios && xcodegen)                       # → Songeulkkol.xcodeproj

scripts/build_android_core.sh [--release]       # → apps/android/app/src/generated/
(cd apps/android && ./gradlew testDebugUnitTest assembleDebug)   # JVM 테스트는 호스트 target/debug/libmobile_bridge를 JNA로 부른다
```

AI 생성(TODO 0단계)은 기기 안에서 한다(`DmFontGenerator`, LiteRT). 모델 파일(약 92MB)은 버전 관리에서 빼고 빌드 전에 `scripts/bundle_dm_models.sh`로 `app/src/main/assets/dm/`에 복사한다(모델 만드는 명령은 스크립트 머리). 없이 빌드하면 「AI로 만들기」가 모델 없음 안내를 띄운다. 시험 화면은 `adb shell am start -n com.gockbobstudio.songeulkkol/app.songeulkkol.LiteRtDmActivity`(extra는 파일 머리).

Android 에뮬레이터 스모크: debug 빌드는 손가락·마우스 입력도 받으므로 `adb shell input motionevent DOWN/MOVE/UP`으로 획을 넣어 저장·생성·미리보기·재실행 복원을 확인할 수 있다. 성능 판정에는 쓰지 않는다.

iPad 실기기 실행은 `apps/ios/Local.xcconfig`에 `DEVELOPMENT_TEAM = <팀 ID>`를 적고 Xcode에서 한다.

## 골격 단계의 결정

골격을 만들며 정한 사항이다. **잠정**은 실측·정책 검토 뒤 다시 정하며, 확정할 항목은 [TODO.md 1단계](../TODO.md#1단계--최소-프로토타입)에서 추적한다.

| 항목 | 현재 값 | 이유 | 상태 |
|---|---|---|---|
| 계약 단일 원천 | Rust 타입(`ink_contract`) + UniFFI, JSON Schema는 골든 파일로 산출 | FFI 타입과 저장 형식을 한 곳에서 관리 | 확정 |
| 취소된 획 | 명령으로 만들지 않고 어댑터가 버림. 기준 fixture 없음 | 취소 획이 저장소에 들어오지 않게 계약 단계에서 차단 | 확정 |
| 네이티브 원본 저장 | `strokes.native_original`이 `files/`의 원본 파일을 참조. 고아 파일 정리는 모든 참조 테이블을 합쳐 판단 | 공통 획과 플랫폼 고유 원본을 함께 보존(TODO 계약) | 확정 |
| 저장소 실패 복구 | 명령은 트랜잭션 하나라 공간 부족(`SQLITE_FULL`·`ErrorKind::StorageFull` → `StoreError::StorageFull`, 앱에는 「저장 공간이 부족하다」)이면 부분 상태 없이 되돌려지고, 같은 `request_id`로 다시 적용하면 리비전이 이어진다. 파일 기록이나 그 뒤 DB 참조 갱신이 실패하면 임시·새 파일을 지워 이전 정상본만 남긴다. 고아 파일 정리는 지우지 못한 항목을 건너뛰고, 브리지 `open`은 정리 실패를 무시한다. 마이그레이션은 단계마다 `user_version`과 함께 한 트랜잭션이라 실패하면 이전 버전에 머물고, 앱보다 새 스키마는 건드리지 않고 거부한다. `project_store` 단위 테스트가 페이지 한도·읽기 전용 `files/`·임시 트리거로 각 실패를 주입한다 | TODO "파일 쓰기 실패·저장 공간 부족·고아 파일 정리·스키마 마이그레이션 실패 복구". 저장 큐가 1초마다 다시 시도하므로 실패한 시도의 잔여물이 복구에 필요한 공간을 잡거나 정리 실패가 열기를 영영 막지 않게 함 | 확정. **남는 한계**: 새 스키마 저장소처럼 영구적인 열기 실패는 재시도로 풀리지 않아 저장 대기량 한도에서 입력이 막힌다. 파일 기록 도중의 공간 부족은 실기기에서 확인 |
| Android 자동 백업 | `allowBackup="false"` | README 정책상 백업 포함 여부를 명시적으로 정해야 하며, 정하기 전에는 손글씨 원본이 기기 밖으로 나가지 않는 쪽을 택함 | 확정(2026-10-02). iOS도 손글씨 저장 폴더(`projects`)를 `isExcludedFromBackup`으로 백업에서 뺐다(`SceneDelegate.support`). 사용자 안내 문구는 정식 안내 단계에서 |
| 최소 OS | Android `minSdk 29`, iOS 17.0 | 개발 편의 기준의 임시값 | 유지(2026-10-02). 실기기 확인이 SM-S937N 한 대뿐이라 낮추거나 올릴 근거가 없다. 여러 기기 점검(TODO 0단계 잔여) 뒤에 다시 본다 |
| iOS 기기군 | iPad 전용(`TARGETED_DEVICE_FAMILY = 2`) | 1차 타깃이 Apple Pencil 사용자 | 유지(2026-10-02). iPad 전용으로 간다. iPhone 지원은 iPad 흐름이 끝난 뒤 후속 판단 |
| iOS 시뮬레이터 아키텍처 | arm64만 빌드(x86_64 제외) | Rust 코어를 arm64 시뮬레이터용으로만 빌드. Apple Silicon 개발 환경 전제 | 잠정. Intel Mac·CI 필요 시 타깃 추가 |
| `androidx.core:core-ktx` | 1.18.0 고정 | 1.19.0은 compileSdk 37을 요구 | 잠정. SDK 37 도입 시 갱신 |
| Android 빌드 JDK | Android Studio 내장 JBR(21) | 시스템 JDK 26은 AGP 호환 미확인 | 개발 환경 기준 |
| 생성 엔진 | `write-fonts` 0.53, `font_core::ttf` 경계 뒤에서만 사용 | 교체 가능하게 격리 | 후보 유지(TODO 기술 검증) |
| 윤곽 생성 | 중심선을 폰트 단위에서 RDP(허용 오차 1 unit)로 단순화한 뒤 `kurbo::stroke`로 지름 `nominal_width`, 둥근 끝·이음 외곽을 만들고 2차 곡선(0.5 unit)으로 바꾼다. 점 하나는 원. 필압은 쓰지 않는다 | 획 윤곽은 필압과 무관한 고정 굵기다(AI 프로젝트의 화면 비트맵 경로는 아래 행). 일직선 위 촘촘한 점은 단순화로 사라진다. 1 unit보다 큰 떨림은 모양으로 남는다: 7자 fixture를 촘촘하게 하고 ±1.5 unit 떨림을 넣으면 최대 음절 2,662점·TTF 33,576B(composite 한도 65,535점). 실기기 떨림은 모름. 떨림을 거르는 평활화는 성긴 획(PencilKit 제어점, 3점 ㄱ)의 꺾임을 크게 옮겨 넣지 않음 | 잠정. 실기기에서 쓴 글씨와 비교, TTF 크기·최대 글리프 점 수 확인 뒤 확정 |
| 화면 비트맵 윤곽(AI 경로) | AI 프로젝트는 획 윤곽 대신 화면에 그린 비트맵을 쓴다. 앱이 저장된 획을 화면과 같은 Ink 렌더러로 음절 칸 [0,1]²과 둘레 여백 `FRAME_SIZE`²(384², 칸 256px, 흰 바탕 검정 잉크 회색조)에 표본·역할마다 한 장씩 다시 그려 `SampleBitmap`으로 넘긴다(`InkBitmaps`, 저장하지 않음). (1) 역할 비트맵을 겹쳐 AI 입력(`ink_bitmap::dm_input`, `prepare`와 같은 정규화), (2) AI 출력 조각은 `redraw` 없이 그대로 윤곽으로 따고, (3) 쓴 슬롯은 역할 비트맵을 marching squares(`trace`)로 윤곽으로 딴다(`ink_bitmap::components`) | AI는 입력 굵기를 따라 그리므로(ML_PLAN 「입력 굵기와 출력 굵기」) 굵기를 따로 맞출 필요가 없고, 필압 굵기가 폰트에 그대로 들어간다. 획 윤곽 경로(`stroke_outline`)는 규칙 기반 236자 프로젝트와 비트맵이 없을 때를 위해 남긴다 | 기기 확인(SM-S937N, 손가락 입력 68자: 입력 굵기 1.04배→출력 1.10배, 앱 경로 23.6초·11,172자). 실제 필압(S펜) 데이터와 PencilKit(iOS) 렌더는 미확인 |
| iOS 획 ID | 앱이 `{sampleId}-{UUID}`로 생성 | `PKStroke.strokeID`는 iOS 27 이상 전용 | 확정 |
| iOS 획 샘플 | `PKStrokePath` 제어점, `stroke.transform` 적용한 캔버스 좌표. 보간점 없음 | 가공된 경로를 그대로 기록하고 출처를 `pencilKitStrokePath`로 표시 | 확정. 브러시 재현 비교는 윤곽 단계에서 |
| iOS 필압 정규화 | `force / (480/115.2)`, 0..1 제한. 모든 점이 0이면 없음 | Apple Pencil `maximumPossibleForce` 기준 | 확정. iPad Air M2 Apple Pencil 실측 force 0.3~4.17에 점 size 3.0~4.4가 따라가 보정이 필요 없다 |
| PencilKit 값 정밀도 | 시간·각도 오차 ~1e-4 | PencilKit 내부 저장 정밀도. 테스트 허용치에 반영 | 관찰 |
| PencilKit 모노라인 굵기 | macOS에서 공통 획을 `StrokeRestorer`로 그리면 점 크기보다 두껍다(크기 6→8px, 16→28px, 32→60px). 제어점은 B-스플라인으로 그려져 성긴 꺾임(3점 ㄱ)이 둥글어진다. 글리프는 `nominal_width` 그대로(0.04 × 400 = 16px) | 공통 획에서 복원한 획이 폰트보다 두꺼워 보일 수 있다. 실제 펜 획의 `PKStrokePoint.size`와 화면 굵기는 macOS에서 알 수 없어 굵기 비교 테스트는 두지 않음(자리 비교는 긴 획이 겹쳐 어긋남을 구분하지 못함) | 관찰·실기기 확인 |
| 실행 취소 | 작성 화면이 소유. PencilKit `undoManager` 비활성, 되돌리기는 현재 역할의 마지막 획 | 네이티브 실행 취소와 공통 이력이 어긋나지 않게 | 확정. 세 손가락 제스처 차단은 실기기 확인 필요 |
| 저장 큐·세션 수명 | `CaptureProject`(SceneDelegate 소유)에서 프로젝트당 한 번 연다. 화면은 주입받아 쓴다 | 화면을 다시 열 때 배타 잠금 충돌·세션 상태 초기화 방지 | 확정 |
| 작성 표본 목록 | 두 앱의 기본 목록은 브리지 `sample_groups()`(= `font_core::coverage::sample_groups()`) A–L 기본 228자(초성 모음 묶음 6개 × 받침 유무 12칸) + M 받침 보완 8자, 모두 236자를 그 순서대로 쓴다. 진행 표시에 그룹을 붙인다(`12/236 (A)`, `230/236 (M·보완)`). 7자 `prototype`은 테스트·기준 fixture 전용. 홈에 시작 전 작성량(브리지 `sample_summary()`, `모두 236자(기본 228 + 받침 보완 8)`)을 보여 준다. 그룹 이름(`M·보완`)도 브리지가 `label`·`group_label`로 만든다. 규칙이 꺼져 있어 받침 보완도 필수라 합계를 먼저 쓴다. (이 목록은 규칙 기반 236자 비교 경로다. 기본 AI 경로는 36자만 쓴다.) 생성 보고서의 `supplement`는 빈 슬롯마다 그 슬롯을 처음 채우는 목록 표본을 골라(역할을 건너뛴 표본도 다시 요청) 미리보기에 `더 쓸 글자 N자`와 `음절 (그룹) — 슬롯 표기` 이유로 보여 준다. 236자 모든 역할을 쓰면 11,172자 전체가 매핑·검증을 통과한다(`mobile_bridge/tests/generate.rs`. 옛 119자 목록에서 재던 생성 15ms·TTF 415KB는 슬롯이 늘어 다시 재야 한다) | 목록을 Rust 한 곳에서만 정의(계약 단일 원천). 표본 ID가 코드 포인트 기반이라 7자로 쓰던 저장소도 그대로 이어진다: 목록에 있는 가·고는 이어 쓰고, 목록에 없는 과·각·국·곽·값의 획은 화면에 나오지 않지만 저장소에 남아 슬롯별 최신 표본 규칙대로 생성에 쓰인다 | 잠정. 정식 안내·진행률 UI는 4단계. 너무 작은 글씨·자모 접촉 같은 품질 기반 보완 요청은 「미작성 음절 평가」의 기준값을 실제 손글씨로 정한 뒤(3–4단계) |
| 작성 화면 재진입 | 앱 실행 후 처음 한 번 저장소의 `resume_state`로 세션(역할별 활성 획, 표본별 다음 순서)을 복원하고 첫 미완료 표본·역할로 이동. 다음 순서는 실행 취소·재작성된 획까지 포함해 저장소가 계산 | 순서 번호 충돌과 보이지 않는 활성 획 방지. Android도 같은 저장소 계산을 씀 | 확정 |
| 표본 다시 그리기 | 쓴 획이 있는 표본만 `sample_strokes`(표본 인덱스, 원본 참조 함께 조회)로 읽고, 원본 디코딩·`PKStroke` 복원은 저장 큐에서 끝낸 뒤 메인 스레드에 넘김 | 표본 전환마다 프로젝트 전체를 읽거나 메인 스레드에서 디코딩하지 않음 | 확정 |
| 캔버스 복원 원천 | 네이티브 원본 우선, 없으면 공통 획에서 `PKStroke` 재구성. 저장 당시 칸 → 현재 칸으로 옮김. 원본은 획 출처(`input_source`)가 자기 플랫폼일 때만 디코더에 넘기고, 다른 플랫폼 획은 공통 획으로 복원 | 플랫폼 고유 데이터 없이도 복구(TODO). 화면 크기·회전 변화 대응. 다른 형식 바이트를 네이티브 디코더에 넣지 않음 | 확정 |
| 입력 출처 추가 | `InputSource::AndroidMotionEvent`를 추가하고 `SCHEMA_VERSION`은 1로 유지 | 기존 값의 의미가 바뀌지 않고 저장된 데이터도 그대로 읽힌다. 새 값을 모르는 이전 앱 버전은 이 획을 읽지 못하지만 출시 전이라 해당 없음 | 확정 |
| 교차 플랫폼 저장 호환 | `fixtures/store/`: Rust 예제(`make_store_fixture`)가 만든 저장소 하나(7자 + Android·PencilKit 원본 획 + 원본 없는 획 + 실행 취소)와 기대값 `expected.json`. Rust·Android JVM·iOS 테스트가 복사본을 열어 이어 쓰기 상태·표본 획·출처·원본·생성 매핑·TTF SHA-256을 비교 | TODO "양쪽에서 동일한 표본 파일을 열어 검증". TTF는 `head` 시각을 0으로 두어 결정적 | 확정 |
| 저장 큐 오류 처리 | 명령은 순서대로 커밋하고, 실패한 명령과 이후 명령은 대기열에 유지해 다음 `enqueue`·`flush` 때 재시도. 작업이 남아 있으면 1초 뒤 스스로 다시 시도(예약은 하나). 원본 첨부 실패는 별도 목록에서 매번 재시도하며 명령 대기열을 막지 않음. 저장소 열기 실패도 다음 시도에 재시도. 리비전 불일치는 현재 리비전으로 1회 재시도 | 실제 획·원본을 버리지 않음(TODO). 입력이 막혀 새 획이 없어도 대기열이 비도록 | 확정 |
| 저장 대기량 한도 | 커밋되지 않은 묶음(한 동작의 명령: 획 저장 + 역할 재배정)이 20개(`maxPendingCommands`/`MAX_PENDING_COMMANDS`) 이상이면 `Status.backlogged`. 원본 첨부 대기는 세지 않음. `enqueue`는 거부하지 않아 한도를 넘긴 획·늦게 온 Ink 확정 획·예비 저장 획도 받는다. 작성 화면은 다음 펜 다운과 버튼(되돌리기·글자 다시 쓰기·다음 글자·만들기)·경계 막대를 막고 저장 상태 줄에 알리며, 쓰던 획은 끊지 않는다(iOS는 펜을 뗀 뒤 캔버스를 끔). 대기열이 비면 풀린다 | TODO "대기량 한도에 도달하면 현재 획을 보호한 뒤 다음 입력을 잠시 막고 저장 상태를 알린다". 평소 대기량은 0~1이라 저장이 계속 실패할 때 잃을 수 있는 획을 두 음절 정도로 묶음. **남는 한계**: 매번 같은 이유로 실패하는 명령이 있으면 재시도해도 비워지지 않아 앱을 다시 시작할 때까지 입력이 막히고, 다시 시작하면 메모리의 대기 획은 사라진다. 격리 처리는 실제 사례를 본 뒤 정한다 | 잠정. 실기기에서 저장 실패를 만들어 확인 |
| 읽기와 대기 명령 | 커밋되지 않은 명령이 남아 있으면 `load*`는 실패. 작성 화면은 빈 캔버스에 입력을 받지 않고 1초 뒤 다시 그림. 복원 실패 시 "다시 시도" 알림 | 화면에 없는 획을 세션이 활성으로 보는 상태 방지 | 확정 |
| 다시 그리기 시점 | 복원·표본 전환 후 다음 레이아웃(`viewDidLayoutSubviews`)에서 칸 크기가 정해진 뒤 실행 | 레이아웃 전 칸 크기 0으로 좌표 변환이 무한대가 되는 문제 방지 | 확정 |
| 읽을 수 없는 원본 | 표본 조회에서 원본 읽기 오류는 없음으로 보고 공통 획으로 복구 | 원본 하나 때문에 표본 전체를 다시 그리지 못하는 문제 방지 | 확정 |
| 저장 재시도 시점 | 작성 화면을 떠날 때, 백그라운드 진입 시(`beginBackgroundTask`로 시간 확보) | 마지막 획 유실 방지 | 확정. 강제 종료 시 메모리 대기열은 사라지며 커밋된 획만 남음 |
| 컴포넌트 키 | `coverage::slots`의 슬롯(초성 모음 6묶음 × 받침 유무, 중성 받침 유무, 종성 배치별) 그대로 | 커버리지 계산과 생성이 같은 키를 써야 "매핑 가능" 판단이 일치 | 잠정. 초성은 2026-09-29에 폰트 205종 측정으로 4그룹에서 6그룹으로 바꿨다(FINDINGS 「모음 묶음 측정」, 같은 묶음 안 오차 0.235 → 0.052). 이하는 옛 4그룹 시절의 폰트 대리 검증(`experiments/composition-level/initial_groups.py`, FINDINGS 「초성 4그룹 제자리 재사용」)이다: 섞임 초성의 모양은 ㅗ형에 가까워 지금 묶음과 맞지만, 제자리 재사용하면 ㅗ↔ㅘ F1 0.56/0.60(민/받침)으로 같은 칸 기준선 0.87/0.95에 못 미치고 받침 유무 차이(0.63~0.70)보다도 크다. 이 어긋남이 6그룹 분리의 근거가 됐고, 위치 보정 규칙은 시험하지 않았다. 측정 도구·목록은 [손글씨 실험 절차](JAMO_PIPELINE.md#손글씨-실험-절차) |
| 슬롯 중복 표본 | 한 슬롯을 여러 표본이 제공하면 가장 나중에 확정된 획이 속한 표본 하나를 쓴다(예: 고·과의 초성 ㄱ → 과) | 재작성한 표본이 바로 반영되도록. 표본 간 평균·선택 UI는 품질 보정 단계에서 판단 | 잠정 |
| 글자 고치기(후처리) | 결과 미리보기에서 고칠 글자를 입력하면 그 글자와 슬롯을 공유하는 글자 수(`coverage::affected`)를 보여 주고, 새 표본 ID(`fix-<코드포인트>-<시각>`)로 그 글자를 다시 쓴다. 이전 표본은 활성으로 남고 슬롯마다 가장 나중 표본이 쓰인다(최근 > 이전 > AI 조각). 끝나면 보관한 AI 응답(`ai_response` 산출물)으로 `rebuild_composed_font`가 조합만 다시 해 게시한다(AI 모델 재실행 없음, 11,172자 Mac release 29ms). 다시 쓴 음절도 슬롯 조합으로만 만든다(별도 글리프 없음) | `RewriteRole`은 이전 획을 비활성화해 되돌리기 후보가 사라지므로 쓰지 않음. 컴포넌트가 원래 칸 위치 그대로라 방금 고친 음절은 쓴 모양과 같고, 뒤에 같은 슬롯이 바뀌면 함께 바뀌어 폰트가 일관됨 | 기본 AI 경로는 이 입력창·되돌리기를 숨기고 검수 화면의 「수정하기」(다시쓰기 목록 = 누른 글자의 조각 출처 글자, `coverage::rewrite_list`)로 대체한다. 이 입력창과 「마지막 고치기 되돌리기」(`SaveQueue.undoLastFix`)는 규칙 기반 236자 프로젝트에서만 보인다. iOS도 검수 화면의 「수정하기」로 같은 세션(`beginFix`)을 쓴다 |
| 컴포넌트 배치 | 원래 음절 칸 위치 그대로(composite 오프셋 0, 변환 없음). 빈 슬롯은 켜진 규칙의 경로(아래 「슬롯 경로」)로만 채우고, 그래도 슬롯이 하나라도 없는 음절은 매핑하지 않은 채 보고서(`written_unmapped`)에 남긴다. 남은 빈 슬롯은 더 쓸 목록 표본으로 바꿔 `supplement`에 담는다(추가 작성 요청) | JAMO_PIPELINE §6 "몰래 채우지 않음". 7자 fixture는 정확히 7자만 매핑 | 1단계 잠정 |
| 슬롯 경로 | 직접 표본이 없는 슬롯의 대체 경로는 `coverage::fallbacks`가 우선순위 순으로 정한다. 초성·중성은 없음(초성 묶음 간 재사용·복합모음 합성은 별도 검증). 종성은 같은 종성의 다른 배치 재사용(세로·가로는 섞임부터, 섞임은 가로부터) → 겹받침 11종만 같은 배치의 홑받침 두 개 합성(둘이 차지한 가로 범위를 반씩 나눠 가로로만 줄인 새 단순 글리프. 세로 획·둥근 끝의 가로 폭도 반이 된다). 쌍받침 ㄲ·ㅆ는 합성하지 않는다. 규칙(`coverage::Rules`)은 기본 꺼짐이고 `coverage::derive`가 켜진 규칙으로만 채운다. `generate`는 규칙 없이, `generate_with`는 규칙을 받아 만들며, 규칙은 직접 표본이 있는 슬롯을 덮지 않고 보고서 `derived`에 채운 슬롯과 경로를 남긴다. 기본 228자에 재사용만 켜면 11,172자 전체가 나오는지 등은 `font_core/tests/paths.rs`가 확인한다 | JAMO_PIPELINE §3·§6: 합성은 검증 전 기본값이 아니고, 직접 표본 → 검증된 규칙 → 추가 작성 순. A–L만으로 충분한지(INPUT_SAMPLES 「앱 적용」 5)를 같은 입력으로 비교할 수 있게 둔다. 브리지·앱은 아직 규칙을 켜지 않는다. 폰트 대리 검증(`experiments/composition-level/compound_finals.py`, FINDINGS 「겹받침 11종 합성」): 같은 변환을 손글씨·고딕 10종의 홑받침에 적용하면 평균 F1(64칸, 한 칸 허용, 이어쓰기 나눔펜 제외 241사례)이 합성 0.801로 겹치기만 한 대조 0.742·앞뒤 바꿈 0.650보다 높아 방향은 맞지만, 손글씨체 8종에서는 0.766 vs 0.721로 격차가 작고 직접 표본 상한(같은 199사례에서 0.986 대 합성 0.791)과 거리가 크다 | 잠정. 합성은 폰트 근거로도 기본값이 될 수준이 아니라 꺼 둔다. 실제 손글씨로 재사용·합성 품질을 평가한 뒤([손글씨 실험 절차](JAMO_PIPELINE.md#손글씨-실험-절차)) 켤 규칙을 정한다 |
| 미작성 음절 평가 | `font_core::evaluate::evaluate(strokes, rules)`가 생성과 같은 글리프 조립(`glyphs::slot_glyphs`: 직접 컴포넌트 → 재사용 → 합성)을 거쳐 글리프마다 한 번 64×64 칸 nonzero 래스터(`raster`, 의존성 없음)로 칠하고, 매핑되는 음절마다 컴포넌트 쌍의 `겹친 칸 ÷ 작은 쪽 칸` 최댓값과 그 두 슬롯을 낸다. 작성했고 모든 글리프가 그 음절의 표본에서 온 음절은 원본 재현(기준선), 나머지는 재조합으로 나눠 개수·평균·p95·최대를 요약하고(작성했지만 재조합에 든 수도 따로), INPUT_SAMPLES 평가 단어(`HELD_OUT_WORDS`)별 값과 겹침이 큰 재조합 음절 20개를 준다. 재사용 글리프는 원래 표본을, 합성 글리프는 재료 두 표본을 출처로 갖는다. 실제 획으로는 `cargo run -p font_core --example evaluate_project -- <저장소> <프로젝트 id> [reuse] [compound]` | 컴포넌트를 쓴 자리 그대로 쓰므로 원본 재현 음절은 사용자가 쓴 모양이고, 그 값은 필체가 원래 자모를 얼마나 붙여 쓰는지의 기준선이다. 재조합만 이보다 높으면 원본만 재현하는 결과다. 작성 여부가 아니라 출처로 나누는 이유: 슬롯 중복 표본은 나중 표본만 쓰므로 작성한 음절도 다른 표본의 자모로 만들어질 수 있다. 떼어 두기(leave-one-out)는 대부분의 슬롯을 표본 하나만 제공해 재료가 없어 쓰지 않는다. `tests/evaluate.rs`는 떨어진 영역(둘 다 0), 자기에게만 맞는 표본(원본 0, 재조합만 그 초성으로 잡힘), 붙여 쓰는 필체(두 평균이 비슷), 재사용 종성 출처를 합성 획으로 확인한다 | 잠정. 통과 기준값·앱 표시·품질 기반 보완 요청 연동은 실제 손글씨 실험 뒤. 대표 음절 수동 평가는 그대로 수동 항목 |
| 윤곽 합치기 | 하지 않음. 획마다 시계 방향 윤곽 하나이고, 획끼리·획 안 꺾임의 겹침은 nonzero 규칙으로 채워짐 | CoreText 렌더링 확인. 이상적 모노라인과 격자 비교(직선·꺾임·지그재그·되꺾임·ㅇ·점)에서 경계 밖 어긋남 0. 합집합 연산은 품질 문제가 보일 때 도입 | 잠정 |
| 생성 검증·게시 | `ttf::validate`로 재파싱해 매핑 글자 집합이 조합한 음절과 같은지 확인(필수 테이블, 공백 아닌 cmap 글자가 빈 윤곽 아님, composite 참조가 단순 글리프, bbox 범위)한 결과만 게시. 스냅샷 뒤에 명령(획 확정·실행 취소·재작성)이 적용됐거나 더 새로운 리비전의 TTF가 이미 있으면 게시하지 않고 `Superseded`(같은 리비전 재생성은 허용). 그래서 작성 중에 끝난 생성 결과는 버려지므로, M3에서는 저장 대기열을 비운 뒤 입력이 없을 때 생성한다 | TODO "수정·취소된 작업은 기존 정상 TTF를 덮어쓰지 않는다". 전체 검증기(OTS 등)는 5단계 | 확정 |
| 생성 잠금 범위 | 브리지 `generate`는 스냅샷 읽기·게시 때만 저장소 잠금을 잡고, 윤곽·TTF 생성은 잠금 밖에서 한다. 생성끼리는 별도 잠금으로 직렬 실행한다. 결과로 검증된 TTF 바이트를 돌려주며, 게시 파일(`ttf_path`)은 다음 게시 때 지워진다 | 생성 중에도 저장 큐의 획 저장이 막히지 않게. 같은 리비전의 두 생성이 뒤바뀐 순서로 게시되어 새 결과를 덮어쓰고 그 파일을 지우는 일 방지 | 확정 |
| 생성 스냅샷 | 리비전과 활성 획을 한 잠금 안에서 두 번 읽는다(별도 읽기 트랜잭션 없음) | 저장소 연결이 하나이고 쓰기는 `&mut self`라 사이에 명령이 끼어들 수 없음. 계획(읽기 트랜잭션)과 다르지만 동등 | 확정 |
| 작성 부족 | 매핑할 음절이 하나도 없으면 `GenerateError::NothingToMap` → 브리지 `BridgeError::NothingToGenerate` | 앱이 "작성이 더 필요함"과 폰트 오류를 구분해 안내 | 확정 |
| 오래된 생성 결과 | 저장소는 `PublishOutcome::Superseded`를 돌려주고, 브리지는 이를 `BridgeError::Superseded{current}`로 던진다(보고서는 버림). 앱은 "작성 내용이 바뀌었어요"와 다시 만들기 버튼으로 안내 | 결과 보고서는 새로 만들 때 다시 나오므로 버려도 됨. 계획(결과값으로 반환)과 다름 | 확정 |
| 폰트 이름 | PostScript 이름은 가족 이름의 ASCII 영숫자. 한글 등 버려지는 글자가 있으면 원래 이름의 FNV 해시를 붙임(ASCII가 하나도 없으면 `Font` + 해시). 버전 문자열은 `ttf::version_string` = `Version 0.001;r{리비전}`이며 고유 ID(name ID 3)에도 들어감 | 설치 시 PostScript 이름 충돌 방지, 다시 만든 폰트를 OS가 구분 | 잠정. Mac 설치로 확인 |
| 진행 상태(앱이 어느 단계에서 종료돼도 이어 하기) | 저장소 `progress` 표(마이그레이션 2단계, 프로젝트당 한 줄)에 호스트가 정한 문자열을 적는다(`StoreHandle.set_progress`/`progress`). 형식은 두 앱이 같은 탭 구분 한 줄(`v1`, 단계, 광고 보상 0/1, 고른 조각 번호, 다시 쓰기 라벨·글자·표본 ID, `capture/Progress.kt`·`CaptureKit/Progress.swift`)이다. 단계는 `generating`(생성 중, 광고 보상 여부 포함)·`review`(고른 조각)·`fixing`(다시 쓸 글자와 표본 ID)·`finishing`(조합 다시 하는 중)·`done`이고 바뀔 때마다 저장 큐에서 쓴다. 앱을 다시 켜면 항상 홈에서 시작하고, 카드가 단계(「검수 중」「다시 쓰기 N자」)를 보여 주며 눌러서 마지막 화면으로 간다: 검수는 검수 화면이 폰트·검수 글자·고른 조각을 저장소에서 스스로 불러오고(`FontLibrary.preview`, `review_chars`, 폰트의 `font_chars`), 다시 쓰기는 `CaptureProject.restoreIfNeeded`가 같은 표본 ID로 세션을 복원하며(이미 쓴 획은 `resume_state`), 생성 중이었으면 작성 화면이 자동으로 다시 생성하고(광고를 끝까지 봤으면 광고 없이) `finishing`이었으면 조합을 다시 한다 | 종료되는 때마다 하던 것을 잃지 않으려고. 메모리(`app.preview`·`app.reviewChars`·`CaptureProject.session`)에만 있던 상태가 프로세스가 죽으면 사라져 검수 화면이 닫히고 다시 쓰기 목록이 지워졌다 | 확정(2026-10-04 사용자 결정: 이미 본 광고는 인정, 홈 카드로 마지막 화면). 생성 중 종료는 모델부터 다시 돈다. 실기기 확인 전 |
| 앱의 AI 생성 경로 | `SaveQueue.generateComposedSeg`: 대기 명령을 모두 커밋한 뒤 생성 큐에서 `writtenFont`(쓴 음절 TTF) → 기기 안 `DmFontGenerator.generate`가 **쓴 글자가 못 채운 슬롯을 덮는 최소 음절**(`coverage::generation_plan`, 36자 기준 201자, KS X 1001 고정 없음)만 `DMF1`로 생성 → `segPlan`이 분할할 음절을 고르고 `SegModel`이 마스크를 냄 → `buildComposedFontSeg`가 슬롯마다 계획이 정한 출처 음절의 조각을 그대로 써(일치도 판정 없음) 조합·게시하고 응답·조각을 보관. 끝나면 `reviewChars`가 정한 검수 글자로 `ReviewActivity`를 연다. 생성기는 부를 때마다 모델을 열고 끝나면 GPU 위임까지 닫는다. 모델이 없으면 `ModelMissing`, 메모리 부족은 `OutOfMemoryError`로 안내. 이미지만으로 TTF를 만드는 `generateAi`는 debug 비교용으로 남아 있다 | 서버와 기기 생성이 같은 입출력(`DMF1`)이라 게시·리비전 규칙을 공유 | 확정 |
| 검수 화면(기본 AI 경로의 마지막 확인) | `ReviewActivity`·`ReviewViewController`: 조각을 다른 글자의 것과 새로 맞춘 글자(`coverage::review_plan`, 한 글자 안 조각 출처가 모두 달라야 하고 모든 AI 슬롯을 덮는 최소 집합, 36자 기준 202자. 덮는 수가 같으면 받침이 덜 나온 글자를 먼저 골라 같은 받침이 몰리지 않는다. ㅡ 모음의 받침 없는 음절 19자는 재조합할 수 없어 만든 글자 그대로)를 만든 폰트로 6열 격자에 보인다. **고르는 단위는 글자가 아니라 조각(초·중·종성 슬롯)이다**: 글자를 누르면 큰 글자와 「초성·중성·종성」 칩이 뜨고, 칩은 여럿 고를 수 있으며 누르는 즉시 적용된다(확인·취소 버튼 없음, 바깥을 누르면 닫히기만 한다). 고른 조각은 같은 슬롯을 가진 다른 글자에서도 그 부분의 획만 칠해진다(`coverage::slot_id`가 글자와 무관한 슬롯 번호를 주고, `glyphs::role_fonts`가 만든 역할별 폰트 3개를 겹쳐 그린다. 조합 폰트와 함께 `review_role` 산출물로 게시한다). 폰트에 없는 글자는 처음부터 모든 조각이 표시된다. 표시가 없으면 「폰트 만들기」, 있으면 「수정하기」: `rewrite_slots`(`ai_font::rewrite_chars_for_slots`)가 고른 조각의 출처 글자(쓴 슬롯은 쓴 글자, 출처 모르면 그 조각을 가진 검수 글자)만 다시쓰기 목록으로 만들고 기존 「써 주세요」 세션(`beginFix`)으로 쓴다. 다 쓰면 재검수 없이 `finishFix`가 조합만 다시 해 미리보기로 간다. 폰트를 못 읽으면 승인하지 못하게 화면을 닫는다. 역할별 폰트가 없으면 글자 전체를 칠한다 | 조각 분리가 맞는지는 모델 판정이 약해 사용자가 조합 글자로 직접 본다. 받침 조각은 하나뿐이라 같은 받침이 든 글자마다 같은 조각이 보이므로, 글자 단위로 고르면 멀쩡한 부분의 출처까지 다시 쓰게 된다 | 확정(2026-10-02 사용자 결정, 조각 단위 선택은 2026-10-04). 실기기 확인 전: 겹쳐 그린 세 겹이 한 글자와 같게 보이는지(경계의 안티앨리어싱) |
| 앱의 생성 경로 | `SaveQueue.generate`: 저장 큐에서 대기 명령을 모두 커밋한 뒤, 별도 직렬 생성 큐에서 `StoreHandle.generate`를 부르고 반환 바이트를 `GeneratedFont`로 돌려준다. 만들기 버튼은 펜 접촉·복원 중에 막고, 생성하는 동안에는 캔버스 입력도 막는다(생성 중 커밋되면 결과가 버려지므로). 소요 시간은 `OSSignposter`(`app.songeulkkol`/`generation`) 구간 | 저장소는 한 번만 열고, 커밋되지 않은 획이 빠진 폰트를 만들지 않으며, 생성 중에도 저장이 막히지 않게 | 확정 |
| 내보내기 | 바이트를 임시 디렉터리에 `{가족 이름}-r{리비전}.ttf`로 써서 `UIActivityViewController`로 공유하고, 미리보기를 닫을 때 지운다(새로 쓸 때 이전 복사본도 비운다). iOS 시스템 등록은 하지 않음 | 저장소 파일은 다음 생성 때 지워지므로 직접 공유하지 않음. Fonts entitlement는 5단계 | 확정 |
| Android 작성 경로 | `InProgressStrokesView`에 펜 다운 때 문맥(표본·역할·칸)을 고정하고 `startStroke`/`addToStroke`/`finishStroke`, 취소(`ACTION_CANCEL`·`FLAG_CANCELED`)는 `cancelStroke`로 버린다. 확정 콜백(`onStrokesFinished`)에서 `Stroke.inputs`를 공통 획으로 변환해 저장 큐에 넣고 배경 뷰(`CanvasStrokeRenderer`)로 옮긴다. 확정을 기다리는 획이 있는 동안 역할 전환·만들기를 막는다 | iOS와 같은 계약·세션 규칙. 확정 콜백이 늦게 와도 펜 다운 때 문맥으로 저장 | 확정 |
| Android 확정 전 손실 방지 | 입력 경로에서 현재 포인터의 점(과거 샘플 포함, 필압은 펜일 때만, 기울기·방향각 없음)을 `PendingStrokes`에 함께 모은다. 펜을 뗐지만 확정 콜백이 오지 않은 획은 `onStop`과 뒤로 가기 1초 시한에 이 점으로 먼저 저장(출처 `android_motion_event`, 원본 없음, 복원은 공통 획)하고, 뒤늦은 Ink 획은 다시 저장하지 않고 그리기만 한다. 예비 저장이 일어나면 `logcat -s Songeulkkol`에 개수만 남긴다. `CaptureActivity`는 `configChanges`로 창 크기·키보드·시스템 화면 모드 변경 때 다시 만들어지지 않게 한다. 창 크기가 바뀌면 진행 중 획은 버리고(옛 칸 기준 문맥), 확정 대기 획이 저장된 뒤 저장소 기준으로 다시 그린다 | 저장 원천은 Ink 확정 입력으로 유지하고, 공개 MotionEvent→`StrokeInput` 변환이 없어 규약을 추측하는 값은 예비 경로에만 둔다 | 확정. **남는 손실 범위**: 화면이 보이는 채로 강제 종료되면 펜 업 전 획과 확정 대기 획, 저장 스레드가 커밋하기 전 대기열이 사라진다 |
| Android 확정 획 렌더링 | 배경층 `CaptureCanvasView`를 소프트웨어 레이어로 두어 `CanvasStrokeRenderer`가 메시 대신 경로로 그리게 한다(`forcePathRendering`은 라이브러리 내부 전용 API라 쓰지 않음) | 기본 메시 렌더링이 Galaxy S25 Edge(Android 16)에서 획 아래로 세로 줄무늬를 번지게 그림(저장된 좌표는 정상, 저장소에서 다시 그려도 재현). 진행 중 획(`InProgressStrokesView`)은 같은 기기에서 문제 없음 | 확정 |
| 실기기 기능 확인 | 2026-09-24 Galaxy S25 Edge(SM-S937N, Android 16), debug 빌드·손가락 입력: 7자 역할별 작성·되돌리기·역할 다시 쓰기, 강제 종료 후 이어 쓰기, 생성·미리보기, TTF 공유 통과. 크래시·ANR 0, Ink 확정 전 예비 저장 0회, 모든 획에 원본 첨부 | TODO 1단계 관문 "전체 경로가 한 번은 작동"(Android). 펜 입력 지연 기준선은 S펜 태블릿·iPad release 빌드로 따로 측정 | 확인(Android). iOS는 아래 「실기기 입력 확인 이력」과 iPad Air 실측 |
| Android 입력 도구 | release 빌드는 스타일러스만, debug 빌드는 손가락·마우스도 받는다 | 측정은 펜으로, 에뮬레이터 스모크는 마우스로 | 잠정 |
| Android 필압·각도 | 배치의 `hasPressure`/`hasTilt`/`hasOrientation`이 거짓이면 `None`. Ink `orientationRadians`를 계약의 `azimuth_rad`에 그대로 넣는다 | 미지원을 0으로 위조하지 않음. 방향 기준축이 PencilKit azimuth와 같은지는 미확인 | 잠정. S펜 실측으로 확인 |
| Android 네이티브 원본 | `androidx.ink:ink-storage`의 `StrokeInputBatch.encode`(획 하나의 입력 배치). 복원은 decode 후 저장 당시 칸 → 현재 칸 행렬로 그린다. 원본이 없거나 읽지 못하면 공통 획으로 재구성 | 원본 직렬화는 저장 스레드에서 하고, 실패해도 공통 획 커밋은 유지 | 확정 |
| Android 내보내기 | 내보낼 때마다 `cacheDir/export/{시각}/{가족 이름}-r{리비전}.ttf`에 새로 써서(하루 지난 복사본만 정리, 받는 앱이 늦게 읽어도 남아 있게) `FileProvider`로 `ACTION_SEND`(`font/ttf`). 미리보기는 `cacheDir/preview/` 복사본으로 `Typeface.Builder`. 생성 결과는 Intent 대신 `SongeulkkolApp.preview`로 넘긴다 | Intent 크기 한도. 프로세스 재시작 시 미리보기는 닫힘 | 확정 |
| Android JVM 테스트 | `app/src/test`에서 호스트용 `libmobile_bridge`를 `jna.library.path`로 로드해 세션·변환·저장 큐·생성을 실제 Rust 저장소로 검사한다. Ink 객체 변환(`InkStrokes`)은 네이티브라 제외 | iOS CaptureKit `swift test`와 같은 방식 | 확정 |
| 화면 모드 | 밝은 화면만. 다크 모드 미지원(iOS `UIUserInterfaceStyle = Light`, Android `Theme.Songeulkkol`에서 `forceDarkAllowed=false`) | 계속 쓰는 앱이 아니라 폰트를 만들 때만 잠깐 쓰므로 필요 없음. 획 색·칸 안내를 흰 배경 한 가지로 맞춤 | 확정 |
| Rust 서식 | `rustfmt.toml` 한 줄 120자 | 기존 코드 밀도 유지 | 확정 |
| 생성물 버전 관리 | Rust `target/`, 생성 바인딩·jniLibs, xcframework, xcodeproj, Info.plist 제외 | 스크립트·XcodeGen으로 재생성 가능 | 확정 |

## 구현 아키텍처 — 펜 반응속도 최우선

설계 제안일: 2026-09-23. **1순위는 펜 끝에서 화면의 잉크까지 걸리는 시간, 2순위는 크로스플랫폼 지원**이다. 아래 구조를 구현안으로 채택했고 최적 여부는 실기기 비교로 확정한다. 입력 지연 측정 결과는 아직 없다([TODO](../TODO.md#펜-성능-예산과-채택-관문)).

### 구조와 기술 선택

**플랫폼별 네이티브 작성 화면 + Flutter 공통 앱 UI + Rust 공통 생성·저장 코어**로 구성한다. 필기 중에는 네이티브 화면이 입력·잉크 표시·자모 전환·실행 취소를 소유한다. 프로젝트 목록·온보딩·보완 목록·폰트 미리보기·내보내기 UI는 Flutter로 공유한다(Flutter는 아직 안 붙였다. 지금은 두 플랫폼 모두 네이티브 화면이다). 두 플랫폼에서 중복 구현하는 범위를 작성 화면과 OS 연동으로 제한한다.

| 경계 | 구현안 | 책임과 선택 이유 |
|---|---|---|
| iOS/iPadOS 작성 | Swift + UIKit + PencilKit `PKCanvasView` | Apple Pencil 입력·잉크 표시를 네이티브 경로에서 처리. 획 추출·역할 관리·브러시 재현 가능성을 먼저 검증 |
| Android 작성 | Kotlin + Jetpack Ink API | S펜 입력과 저지연 잉크 표시. 작성 도구 UI는 네이티브로 구성하고 잉크 경로와 상태 갱신을 분리 |
| 일반 앱 UI | Flutter 모듈 + 플랫폼별 호스트 | 두 플랫폼에서 화면과 UX 공유. 작성 화면은 별도 `UIViewController` / `Activity`로 전환하는 구조를 기본값으로 사용 |
| 공통 도메인 | Rust 라이브러리 | 자모·표본 모델, 좌표 변환, 윤곽 생성·보정, 배치, 커버리지, TTF 생성·검증 |
| 공통 저장 | Rust 저장 서비스 + SQLite 트랜잭션 + 프로젝트 파일 | 획·수정 이력·버전의 저장 주체를 하나로 유지. 플랫폼 고유 원본과 공통 획을 함께 보존 |
| OS 연동 | Swift/Kotlin 어댑터 | 파일 선택·공유·앱 수명주기·펜 기능 감지. 플랫폼 기능을 도메인 코어에서 분리 |

Flutter는 화면 일부를 네이티브 앱에 통합하는 [add-to-app](https://docs.flutter.dev/add-to-app)을 지원한다. 기본안은 작성 화면 위에 Flutter를 겹치지 않는 화면 단위 통합이다. [Platform Views의 성능 절충](https://docs.flutter.dev/platform-integration/android/platform-views)을 고려한 설계 판단이며, 이 방식이 항상 더 빠르다고 가정하지 않고 실제 비교한다. Android의 [Ink API](https://developer.android.com/develop/ui/compose/touch-input/stylus-input/about-ink-api)는 저지연 그래픽 경로를 제공하며, Apple에서는 [PencilKit](https://developer.apple.com/documentation/pencilkit/pkcanvasview)을 첫 후보로 검증한다.

| 대안 | 판단 |
|---|---|
| Flutter에서 펜 이벤트 처리·그리기까지 통일 | 코드 공유는 높지만 최우선 입력 경로를 공통 UI 실행·렌더링에 묶으므로 기본안에서 제외. 비교용 프로토타입으로만 평가 |
| Flutter 안에 네이티브 캔버스 삽입 | 화면 통합은 편리하지만 합성·제스처 간섭을 측정해야 함. 독립 네이티브 화면과 같은 지연·품질을 달성할 때만 채택 |
| 모든 UI를 Swift/Kotlin으로 각각 구현 | 입력 기준선 구현에 사용. 일반 화면까지 중복 구현하는 비용 때문에 기본 제품 구조로는 보류 |
| UIKit/Metal·Android 저지연 그래픽 직접 구현 | 기존 잉크 API로 성능 또는 원본 보존 요구를 충족하지 못할 때 해당 플랫폼 어댑터만 교체. 처음부터 렌더러 전체를 직접 만들지 않음 |

### 입력과 무거운 작업의 실행 경로 분리

```text
펜 → OS 입력 → 네이티브 잉크 표시 → 디스플레이
                  │
                  └ 획 확정 → 비동기 저장 큐 → 공통 프로젝트 저장소
                                              │
                                              └ 작업 큐 → Rust 윤곽·조합·TTF
                                                           │
                                                진행률·완료 → 공통 UI
```

- 펜 이동 이벤트마다 Dart 호출·JSON 직렬화·Rust 윤곽 계산·DB 쓰기·전체 화면 재빌드를 하지 않는다. 입력 콜백은 네이티브 잉크 처리와 필요한 최소 기록만 수행하고 동기 파일 I/O와 작업 완료 대기를 금지한다.
- 활성 획은 네이티브 잉크 API가 처리하고 확정 획은 캐시한다. 직접 렌더링이 필요한 경우에도 변경 영역만 갱신하며, 완료 획으로 전환할 때 깜빡임·획 끝 점프가 없어야 한다.
- API가 제공하는 실제·이력 샘플과 예측 샘플을 구분한다. 예측점은 표시용이며 영구 원본·글리프 생성에 넣지 않는다. PencilKit처럼 가공된 획 경로를 제공하는 경우 이를 센서 원시 데이터로 부르지 않고 출처를 기록한다.
- 펜 다운 시 표본 ID·초중종 역할·좌표 변환을 고정한다. 획 진행 중 역할 전환은 완료 뒤 적용하고, 확대·회전은 잠그거나 이벤트별 변환을 보존한다. palm rejection·멀티터치·취소 이벤트에서 유령 획과 잘못된 역할 배정을 막는다.
- 획 완료 뒤 불변 스냅샷을 저장 큐로 넘긴다. 프레임마다 전체 `PKDrawing`이나 프로젝트를 복사하지 않는다.
- 저장은 직렬 작업자, 윤곽·생성은 별도 제한된 작업 큐로 실행한다. FFI 호출 자체를 비동기로 간주하지 않는다. 펜 접촉 중에는 생성 작업을 중단 가능한 작은 단위로 유예한다.
- 미리보기 요청은 최신 프로젝트 리비전만 유지하며 오래된 결과를 버린다. 저장 대기열은 실제 획을 버리지 않고 보존한다. 대기량 한도에 도달하면 현재 획을 보호한 뒤 다음 입력을 잠시 막고 저장 상태를 알린다.

### 공통 데이터·호출·복구 계약

- `Stroke`에 `strokeId`, `sampleId`, `role(L/V/T)`, 원본 음절·배치 유형, 순서, 좌표계·변환 행렬, 시간 기준, x/y·시간·필압·기울기 등 제공된 속성, 도구·브러시 버전, 입력 API 출처를 기록한다. 미지원 속성은 0으로 위조하지 않고 없음으로 표현한다.
- 플랫폼 고유 원본과 버전 있는 공통 획 형식을 함께 저장한다. 네이티브 원본은 충실한 복구용, 공통 획은 교차 플랫폼 편집·생성용이다. 화면 좌표와 음절 좌표를 왕복 검증하고 원본을 파괴하는 정규화를 하지 않는다.
- MVP 브러시는 재현 가능한 한 종류로 제한한다. 네이티브 브러시 모양을 중심선·필압만으로 복원할 수 있다고 가정하지 않으며, 차이가 크면 어댑터의 윤곽/고해상도 마스크 추출 또는 브러시 교체를 검증하고 원본은 유지한다.
- Swift/Kotlin에서 Rust를 부르는 얇은 바인딩을 둔다. Flutter는 플랫폼 서비스에 `openCapture`, `loadProject`, `generate`, `cancel`, `export` 같은 명령을 보내고 요약·진행률·결과만 받는다. 브리지로 펜 샘플을 실시간 왕복시키지 않는다.
- 명령에 `projectId`, `revision`, `requestId`를 포함한다. 획 확정·실행 취소·재작성은 공통 명령으로 기록하고, 중복 호출 방지·취소·오류·버퍼 소유권·해제 책임을 바인딩 계약에 명시한다. 네이티브 실행 취소와 공통 이력이 어긋나지 않게 한다.
- 프로젝트당 저장 서비스 한 곳만 쓴다. 획 확정 트랜잭션 후 저장 완료를 표시하고, 저장 전 종료 시 손실 가능 범위를 명시한다.
- 외부 원본 파일은 임시 파일 기록 → 원자적 교체 → DB 참조 갱신 순서로 게시하고, 중간 종료 시 이전 정상본을 유지한다. 파일 쓰기 실패·저장 공간 부족·고아 파일 정리·스키마 마이그레이션 실패에서 복구한다.
- 생성 작업은 특정 리비전의 스냅샷을 읽고 임시 TTF를 만든다. 전체 검증에 통과한 파일만 결과로 게시하며, 수정·취소된 작업은 기존 정상 TTF를 덮어쓰지 않는다. 캐시는 원본 해시·브러시·조합 규칙·엔진 버전으로 무효화한다.
- v1 앱 지원은 iPadOS/iOS·Android를 대상으로 한다. Windows/macOS에서 TTF를 쓰는 것과 데스크톱 작성 앱을 제공하는 것은 구분한다. 데스크톱·웹 작성 앱은 후속 범위다.

위 계약의 구현 여부와 확정 사항은 아래 「골격 단계의 결정」 표가 기준이다. 표에 없는 항목은 구현을 확인하지 않았다.

### 펜 성능 예산과 채택 관문

아래는 **초기 목표 제안**이며 아직 측정하지 않았다. 기기·OS·주사율별 기준선은 1단계에서 기록하고 수치를 확정한다. 120Hz의 8.3ms, 60Hz의 16.7ms는 화면 한 프레임의 시간이며 전체 펜 입력 지연과 동일하지 않다.

| 지표 | 초기 목표·판정 방법 |
|---|---|
| 펜 끝→보이는 잉크 | 고속 촬영으로 시작점·연속 이동·급회전을 각각 측정. 120Hz 기기 p95 25ms 이하, 60Hz 기기 p95 40ms 이하를 우선 검증. 예측 설정과 측정 오차도 기록 |
| 통합에 따른 추가 지연 | 같은 기기·주사율·브러시의 독립 네이티브 기준선 대비 p95 증가 1프레임 미만. 절대 지연 목표도 함께 충족 |
| 앱 소유 입력 콜백 작업 | 시스템 잉크 API 내부 비용과 분리해 p95 1ms 이하를 초기 목표로 추적. 메인 스레드 동기 I/O·생성 작업 0건 |
| 끊김·정확성 | 빠른 필기·긴 획·화면 가장자리·손바닥 접촉·취소에서 앱이 받은 확정 샘플의 의도치 않은 누락 0건, 예측점 영구 저장 0건. API 내부 샘플링과 앱 손실을 구분 |
| 부하·장시간 사용 | 자동저장·미리보기·TTF 생성 부하 및 10분 연속 필기에서도 위 예산 충족. p50/p95/p99·최대 정지 시간·메모리·발열·주사율 변화 기록 |

Platform View 삽입안이 예산을 넘으면 독립 작성 화면을 유지한다. 기본 네이티브 잉크 API 자체가 실패하면 해당 어댑터를 직접 입력·렌더링 구현으로 교체해 재측정한다. 코드 공유율을 이유로 입력 기준을 완화하지 않는다.

### 실기기 입력 확인 이력

정밀 수치가 아니라 동작 확인이다. 입력 지연은 어느 기기에서도 정밀 측정하지 않았다.

| 날짜·기기 | 확인한 것 |
|---|---|
| 2026-09-25 Galaxy S25 Edge | 한 번 입력 실험 목록 54자(가로 10·섞임 9·세로 35): 사용자가 막대로 확인한 역할 대비 자동 분리 오배정 1자(펥, 여백 0.011로 확인 권고 대상)·획 1/284, 확인 권고 2자(0.011·0.015). 사용자도 쓸 만하다고 판단해 가중치 0.05·확인 기준 0.02를 유지했다. 역할별로 끊어 쓴 단계 입력 124자는 음절 19.4% 오배정이라 이어 쓰는 쪽이 분리가 훨씬 잘 맞는다 |
| 2026-09-27 Galaxy Tab S6 Lite(SM-P615N, Android 13, 60Hz) | 실험 목록 50자·251획에서 모든 샘플에 필압·기울기·방위각이 정상 기록(스타일러스일 때만). 화면 브러시가 필압에 반응 안 하는 `StockBrushes.marker()`였던 버그를 `pressurePen()`으로 고쳐 굵기가 필압을 따라가는 것도 확인. 손을 얹은 채 S펜으로 필기해도 펜 입력만 잡혔다(palm rejection, 사용자 확인, 반복 시험 아님). 입력 지연은 체감만 봤고(debug, `input-motionprediction` 미적용) 태블릿이 오래돼(60Hz, 스냅드래곤 720G) 정밀 측정은 사용자 결정으로 보류 |
| 2026-09-27 iPad Air 13"(M2) + Apple Pencil | 작성(캡처) 화면에서 필압·기울기·방위각 정상 기록. 브러시 `.monoline`(필압 무반응)을 `.pen`으로 고쳐 확인. **획 유실 버그**를 찾아 고쳤다: 자모 역할이 바뀔 때 `canvas.drawing`을 통째로 바꿔 다시 칠했는데, 펜을 뗀 뒤 PencilKit이 그 획을 반영하기까지(관측 약 100ms) 대입이 겹치면 반영 전 획이 지워졌다(대입 후 60ms 안에 시작된 획 4개 전부 유실, 그 이상 간격 55개는 정상). 펜 다운 문맥을 FIFO 큐로 추적하고(`CaptureSession`) 색은 `canvas.drawing`을 건드리지 않는 별도 오버레이 레이어에서만 칠하도록 고쳤다. CaptureKit 테스트 49개가 큐 정착·시간 초과·근접 매칭을 덮는다 |

주의: 획 윤곽 생성(`outline.rs`)은 필압을 쓰지 않고 고정 굵기로 그린다. AI 프로젝트는 화면 비트맵(필압 굵기 반영)에서 윤곽을 따므로 화면 굵기가 폰트에 들어가지만(위 「화면 비트맵 윤곽」), 규칙 기반 236자 프로젝트는 아직 고정 굵기다.

## 규칙

- 계약 필드를 바꾸면 JSON Schema 골든 테스트가 실패한다. 저장 의미가 바뀌면 `SCHEMA_VERSION`을 올리고 `project_store` 마이그레이션을 추가한다.
- 코어 호출은 메인 스레드·입력 콜백에서 하지 않는다. 저장은 직렬 큐, 생성은 별도 작업 큐에서 부른다.
- 입력 성능 판정은 실기기 release 빌드로만 한다.
