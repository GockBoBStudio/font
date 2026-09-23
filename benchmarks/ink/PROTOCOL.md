# 실측 절차 (iPad · S펜 태블릿)

[README](README.md)의 기록 형식을 따른다. 에뮬레이터·시뮬레이터 결과는 쓰지 않는다. 측정은 사용자가 실기기에서 한다.

## 준비

- release 빌드. iOS는 Xcode Release 구성, Android는 `scripts/build_android_core.sh --release && ./gradlew assembleRelease`(release는 펜 입력만 받음).
- 기기 기록: 모델, OS 빌드, 주사율(측정 중 고정), 펜 세대/모델, 앱 커밋 해시, 의존성 버전(PencilKit=OS, `androidx.ink` 버전).
- 계측: iOS Instruments(Points of Interest + `app.songeulkkol` signpost), Android Perfetto(`generate` 비동기 구간). 표시 지연은 고속 촬영(240fps 이상)으로 판정한다. 손글씨 내용은 기록에 남기지 않는다.

## 과제 (조건마다 20회)

| task | 방법 |
|---|---|
| `start` | 정지 상태에서 펜 다운 → 첫 잉크 표시까지 |
| `continuous` | 칸 안에서 일정 속도로 직선 |
| `sharp-turn` | ㄱ·ㄴ 꺾임. 예측 켜짐/꺼짐 비교, 끝점 점프 기록 |
| `long-stroke` | 칸 밖까지 이어지는 긴 획 |
| `edge` | 화면 가장자리 근처 획 |
| `palm` | 손바닥을 댄 채 쓰기. 유령 획 0건 확인 |
| `cancel` | 획 도중 시스템 취소(알림·제스처). 저장된 획 0건 확인 |

조건: `native-standalone`(현재 앱의 작성 화면) → `load-save`(빠른 연속 획으로 저장 대기 발생) → `load-generate`(만들기 직후 이어 쓰기). `long-10min`은 10분 연속 필기.

## 함께 확인할 것

- **필압 상수**: iOS `StrokeConverter.maxForce`(잠정 480/115.2)를 보정한다. 세게 눌렀을 때의 `PKStrokePoint.force` 최댓값을 기록한다. Android는 Ink가 0..1로 주므로 최댓값과 분포만 기록한다.
- **방향각 기준**: 같은 기울기로 쓴 획의 `azimuth_rad`가 두 플랫폼에서 같은 축 기준인지 비교한다(Android는 Ink `orientationRadians`를 그대로 넣음).
- **iPad 세 손가락 실행 취소**: 작성 화면에서 시스템 실행 취소 제스처가 획을 지우지 않는지(앱 되돌리기만 동작) 확인한다.
- **저장 누락**: 측정 뒤 저장 상태(`저장 r…`)의 대기 수가 0이고, 다시 열었을 때 모든 획이 복원되는지 확인한다(`dropped_samples`).
