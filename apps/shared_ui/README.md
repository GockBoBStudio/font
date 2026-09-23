# 공유 앱 화면 (Flutter 모듈) — 관문 대기

이 디렉터리는 비어 있다. [TODO.md](../../TODO.md#실행-순서와-의사결정-관문) 1단계 조건에 따라 **입력 지연 기준선을 기록하기 전에는 공통 UI 프레임워크를 확정하지 않는다.**

관문을 통과하면 여기에 Flutter 모듈(`flutter create --template module`)을 만들고 다음 지점에 붙인다.

| 플랫폼 | 연결 지점 | 방식 |
|---|---|---|
| iOS | `apps/ios/Songeulkkol/SceneDelegate`의 `UINavigationController` | `FlutterViewController`를 화면 단위로 push |
| Android | `apps/android/.../MainActivity` | `FlutterActivity` / `FlutterFragment` 화면 단위 전환 |

- 작성 화면(`CaptureViewController` / `CaptureActivity`)은 네이티브에 남긴다. Flutter를 작성 화면 위에 겹치지 않는다.
- Flutter는 플랫폼 서비스에 `openCapture`·`loadProject`·`generate`·`cancel`·`export` 같은 명령만 보내고, 요약·진행률·결과만 받는다. 펜 샘플을 브리지로 보내지 않는다.
