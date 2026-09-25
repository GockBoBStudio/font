# 외부 공개 코드

2026-09-25에 받은 원본 그대로다. 고친 내용은 docs/ML_PLAN.md 「학습」 「코드」 절에 따라 따로 커밋해, 원본과의 차이를 git으로 볼 수 있게 한다.

| 폴더 | 저장소 | 커밋 | 라이선스 |
|---|---|---|---|
| `fewshot-font-generation/` | https://github.com/clovaai/fewshot-font-generation | `9d2b6ace3e23199e2a896de329d4c16489b09a96` | MIT. 단 `FUNIT/`와 `base/modules/modules.py`는 NVlabs FUNIT 출처(CC BY-NC-SA 4.0) |
| `dmfont/` | https://github.com/clovaai/dmfont | `488a8e823920d94ea3f544bad9fe8e34929d8c04` | MIT |

## 버전 관리에서 뺀 파일

폰트와 이미지(`*.ttf`, `*.png`, `*.jpg`)는 커밋하지 않는다. 예제 폰트 중 어비(UhBee)는 파일 재배포가 금지돼 있다. 학습에 필요한 것은 `fewshot-font-generation/data/kor/source.ttf`(내용 폰트)뿐이다.

다시 받기:

```bash
cd ml/vendor
git clone https://github.com/clovaai/fewshot-font-generation /tmp/ffg
git -C /tmp/ffg checkout 9d2b6ace3e23199e2a896de329d4c16489b09a96
cp /tmp/ffg/data/kor/source.ttf fewshot-font-generation/data/kor/
```

## 체크포인트

`korean-handwriting.pth`(DM-Font 한국어, 192,362,333바이트)는 `ml/runs/pretrained/`에 둔다(버전 관리 제외).

- 받는 곳: https://github.com/clovaai/dmfont/releases/download/v1.0.0/korean-handwriting.pth
- SHA-256: `e5b28ca6793429b5e8bc77ed07ef166c7dfce91e089f068cc86318897700cae0`
