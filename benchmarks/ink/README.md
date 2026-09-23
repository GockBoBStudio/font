# 펜 입력 실측 기록

[TODO.md 「펜 성능 예산과 채택 관문」](../../TODO.md#펜-성능-예산과-채택-관문)의 측정 결과를 기록한다. 에뮬레이터·시뮬레이터 결과는 판정에 쓰지 않는다.

- 한 행은 기기·빌드·조건 조합 하나다. 반복 횟수는 최소 20회다.
- 조건 비교 순서: `native-standalone` → `integrated` → `load-save` / `load-generate`.
- 고속 촬영 원본과 Instruments / Perfetto 트레이스는 `raw/` 아래 행 ID 폴더에 두고 `raw_path`에 적는다. 계측 로그에 손글씨 내용은 남기지 않는다.
- 소프트웨어 타임스탬프만으로 디스플레이 표시 완료를 주장하지 않는다. 그렇게 측정한 행은 `method`에 `software-only`로 표시한다.
- `verdict`는 `pass` / `fail` / `inconclusive`이며, 목표 수치는 1단계 기준선 측정 뒤 확정한다.

| 컬럼 | 의미 |
|---|---|
| `id` | 행 ID (`YYYYMMDD-기기-조건-n`) |
| `device` / `os` / `refresh_hz` | 기기 모델, OS 빌드, 측정 중 주사율 |
| `pen` | Apple Pencil 세대 / S펜 모델 |
| `app_build` / `build_type` | 커밋 해시, `release` |
| `deps` | PencilKit·Ink API·Flutter 등 관련 의존성 버전 |
| `condition` | `native-standalone` / `integrated` / `load-save` / `load-generate` / `long-10min` |
| `task` | `start` / `continuous` / `sharp-turn` / `long-stroke` / `edge` / `palm` / `cancel` |
| `prediction` | `on` / `off` |
| `method` | `high-speed-camera` / `instruments` / `perfetto` / `software-only` |
| `repeats` | 반복 횟수 |
| `p50_ms` / `p95_ms` / `p99_ms` / `max_stall_ms` | 펜 끝→잉크 지연, 최대 정지 |
| `callback_p95_ms` | 앱 소유 입력 콜백 작업 p95 |
| `dropped_samples` / `persisted_predicted` | 의도치 않은 확정 샘플 누락, 영구 저장된 예측점 수 (둘 다 0이어야 함) |
| `peak_mem_mb` / `thermal` | 최대 메모리, 발열 상태 |
| `raw_path` | 원시 계측 자료 경로 |
| `verdict` / `notes` | 판정, 비고 |
