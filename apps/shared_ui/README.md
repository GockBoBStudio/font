# 공유 앱 화면 (Flutter 모듈)

이 디렉터리는 아직 비어 있다. 입력 지연 실측을 기다리던 관문은 2026-09-25에 "측정 병행"으로 바꿨다([TODO.md](../../TODO.md#실행-순서와-의사결정-관문)). 4단계 UX 구현에서 여기에 Flutter 모듈(`flutter create --template module`)을 만들고 다음 지점에 붙인다.

| 플랫폼 | 연결 지점 | 방식 |
|---|---|---|
| iOS | `apps/ios/Songeulkkol/SceneDelegate`의 `UINavigationController` | `FlutterViewController`를 화면 단위로 push |
| Android | `apps/android/.../MainActivity` | `FlutterActivity` / `FlutterFragment` 화면 단위 전환 |

- 작성 화면(`CaptureViewController` / `CaptureActivity`)은 네이티브에 남긴다. Flutter를 작성 화면 위에 겹치지 않는다.
- Flutter는 플랫폼 서비스에 `openCapture`·`loadProject`·`generate`·`cancel`·`export` 같은 명령만 보내고, 요약·진행률·결과만 받는다. 펜 샘플을 브리지로 보내지 않는다.
