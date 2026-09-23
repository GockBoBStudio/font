// swift-tools-version: 5.9
// 작성 화면의 UI 없는 로직(획 변환·역할 상태·저장 큐)과 Rust 바인딩을 묶는다.
// macOS 슬라이스로 이 Mac에서 `swift test`를 돌린다. 먼저 scripts/build_ios_core.sh를 실행한다.
import PackageDescription

let package = Package(
    name: "CaptureKit",
    platforms: [.iOS(.v17), .macOS(.v14)],
    products: [
        .library(name: "CaptureKit", targets: ["CaptureKit"]),
    ],
    targets: [
        .binaryTarget(name: "MobileBridgeFFI", path: "Generated/MobileBridge.xcframework"),
        .target(
            name: "MobileBridge",
            dependencies: ["MobileBridgeFFI"],
            path: "Generated/Swift"
        ),
        .target(name: "CaptureKit", dependencies: ["MobileBridge"]),
        .testTarget(name: "CaptureKitTests", dependencies: ["CaptureKit"]),
    ]
)
