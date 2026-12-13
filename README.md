# 손글꼴: 손글씨 36자로 한글 폰트를 만드는 온디바이스 앱

<img src="store-assets/screenshots/raw/02_preview.png" width="240" align="right" alt="앱이 만든 손글씨 폰트로 예시 문장을 보여 주는 미리보기 화면">

펜으로 안내된 한글 36자를 쓰면, 폰 안의 AI가 나머지 글자를 채워 11,172자 TTF 폰트를 만드는 Android·iOS 앱이다. 손글씨를 서버로 보내지 않는다. 앱 이름 결정 과정은 [이름 결정 이력](store-assets/APPNAME.audit.md)에 있다.

## 결과 (실기기 측정)

| 항목 | 결과 | 근거 |
|---|---|---|
| Android(SM-S937N), 「AI로 만들기」부터 폰트까지 | 30.4초 | [PLANNING](docs/PLANNING.md) |
| iPad Air(M2), Core ML로 11,172자 생성 | 18.7초 | [DEVELOPMENT](docs/DEVELOPMENT.md) |
| 디코더를 GPU fp16 계산으로 바꾼 뒤 | 디코더 42~47초 → 약 21초, 전체 61초 → 35초 | [ML_PLAN](docs/ML_PLAN.md) |
| 조각 분할 모델 IoU(초/중/종, 시험 3폰트) | 규칙 기준선 0.909/0.863/0.922 → 0.961/0.964/0.992 | [조각 품질 이력](docs/PIECE_QUALITY_JOURNEY.md) |
| 공개 DM-Font 재현(처음 보는 필체 × 학습 글자, SSIM) | 0.7056 (논문 0.704) | [ML_PLAN](docs/ML_PLAN.md) |

## 어떻게 만드나

1. 쓴 36자의 획에서 자모 슬롯(초성·중성·종성의 위치별 형태)을 그대로 뽑는다.
2. 빠진 슬롯 272개를 덮도록 고른 최소 201자를 공개 DM-Font 모델이 폰 안에서 만든다(Android LiteRT, iOS Core ML).
3. 분할 모델(`seg_unet.tflite`, 1.97MB)이 만든 글자를 초·중·종성 조각으로 가른다.
4. Rust 코어(`crates/font_core`)가 조각을 조합해 11,172자 TTF를 만든다.
5. 조각이 맞게 갈렸는지는 사용자가 검수한다. 새로 맞춘 글자 약 200자를 한 화면에서 보고 이상한 글자를 누르면, 그 조각을 만든 글자만 다시 쓰면 된다.

검수를 사람에게 맡긴 데는 이유가 있다. 규칙 필터, 빼기 방식, 분할 모델로 자동 판정을 차례로 시도했지만 AI가 글자를 잘못 만든 경우는 자동으로 걸러 내지 못했다. 시도와 실패는 [조각 품질 이력](docs/PIECE_QUALITY_JOURNEY.md)에 남겼다.

## 구조

```text
crates/font_core       자모 분해·배치, 조각 떼기, 윤곽, 조합, TTF 생성
crates/ink_contract    획·명령 저장 형식(단일 원천)
crates/project_store   SQLite 트랜잭션 저장
crates/mobile_bridge   Swift/Kotlin용 UniFFI 바인딩
apps/android           Ink API 작성 화면, 기기 안 AI 생성(LiteRT)
apps/ios               PencilKit 작성 화면, Core ML 생성
ml/                    DM-Font 실험·변환, 조각 분할 모델 학습
```

## 빌드와 검사

```sh
scripts/check_all.sh        # Rust·Android·iOS 검사 전부
cargo test --workspace      # 계약·골든·저장·TTF 테스트
```

준비물과 나머지 명령은 [DEVELOPMENT](docs/DEVELOPMENT.md)에 있다.

## 문서

- [DEVELOPMENT](docs/DEVELOPMENT.md): 개발 환경과 코드 구조
- [ML_PLAN](docs/ML_PLAN.md): AI 생성 경로, 기기 안 변환, 측정
- [조각 품질 이력](docs/PIECE_QUALITY_JOURNEY.md): 조각 분리 품질을 올리려고 한 시도와 결과
- [JAMO_PIPELINE](docs/JAMO_PIPELINE.md): 자모 구분과 조합 설계
- [PLANNING](docs/PLANNING.md): 기획 검토와 출시 기준
- [TODO](TODO.md): 남은 일

## 서드파티

`ml/vendor/`의 DM-Font와 fewshot-font-generation은 각 폴더의 LICENSE를 따른다. 앱에 넣은 글꼴은 OFL이며 라이선스 파일을 함께 둔다. `datasets/`에는 폰트 목록과 라이선스 점검표만 있고 폰트 파일은 없다.
