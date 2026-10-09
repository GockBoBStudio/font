import java.util.Properties

plugins {
    id("com.android.application")
}

// 보상형 광고(AdMob) ID. debug는 항상 구글 공개 테스트 ID(실제 광고를 개발 중에 누르면 계정이 정지될 수 있다).
// release는 local.properties(`admob.appId`, `admob.rewardedUnitId`)의 실제 값을 쓰고, 없으면 테스트 ID로 두고 경고한다.
val localProps = Properties().apply { rootProject.file("local.properties").takeIf { it.exists() }?.reader()?.use(::load) }
val testAppId = "ca-app-pub-3940256099942544~3347511713"
val testRewardedUnitId = "ca-app-pub-3940256099942544/5224354917"
// 둘 중 하나만 있으면 실제 ID와 테스트 ID가 섞이므로 둘 다 있을 때만 실제 값을 쓴다.
val realAppId = localProps.getProperty("admob.appId")
val realRewardedUnitId = localProps.getProperty("admob.rewardedUnitId")
val hasRealAdmob = realAppId != null && realRewardedUnitId != null
val admobAppId = if (hasRealAdmob) realAppId!! else testAppId
val admobRewardedUnitId = if (hasRealAdmob) realRewardedUnitId!! else testRewardedUnitId

// 릴리즈 서명. key.properties(버전 관리 제외)는 android-release-setup이 키체인 비밀번호로 만든다.
// 없으면 release도 debug 키로 서명하고 경고한다(입력 기준선 측정은 키 없이도 release로 한다).
val keyProps = Properties().apply { rootProject.file("key.properties").takeIf { it.exists() }?.reader()?.use(::load) }
val hasReleaseKey = keyProps.getProperty("storeFile") != null

android {
    namespace = "app.songeulkkol"
    compileSdk = 36
    // NDK 버전은 scripts/build_android_core.sh와 맞춘다.
    ndkVersion = "28.2.13676358"

    signingConfigs {
        if (hasReleaseKey) {
            create("release") {
                storeFile = file(keyProps.getProperty("storeFile"))
                storePassword = keyProps.getProperty("storePassword")
                keyAlias = keyProps.getProperty("keyAlias")
                keyPassword = keyProps.getProperty("keyPassword")
            }
        }
    }

    defaultConfig {
        applicationId = "com.gockbobstudio.songeulkkol"
        // 잠정값. 지원 기기 후보 실측 후 확정한다(TODO 1단계).
        minSdk = 29
        targetSdk = 36
        versionCode = 1
        versionName = "0.1.0"
    }

    androidResources {
        // 기기 안 AI 생성 모델(assets/dm, scripts/bundle_dm_models.sh)은 압축하지 않고 넣어 파일 그대로 메모리에 올린다.
        noCompress += listOf("tflite", "bin")
    }

    buildFeatures {
        buildConfig = true
    }

    buildTypes {
        debug {
            manifestPlaceholders["admobAppId"] = testAppId
            buildConfigField("String", "ADMOB_REWARDED_UNIT_ID", "\"$testRewardedUnitId\"")
        }
        release {
            manifestPlaceholders["admobAppId"] = admobAppId
            buildConfigField("String", "ADMOB_REWARDED_UNIT_ID", "\"$admobRewardedUnitId\"")
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName(if (hasReleaseKey) "release" else "debug")
        }
    }

    sourceSets {
        getByName("main") {
            // scripts/build_android_core.sh가 생성한다(버전 관리 제외).
            kotlin.directories.add("src/generated/kotlin")
            jniLibs.directories.add("src/generated/jniLibs")
        }
    }

    testOptions {
        unitTests.all {
            // JVM 테스트는 호스트용 코어(scripts/build_android_core.sh가 만드는 target/debug/libmobile_bridge.*)를 JNA로 부른다.
            // iOS가 CaptureKit을 macOS `swift test`로 검증하는 방식과 같다.
            it.systemProperty("jna.library.path", rootProject.file("../../target/debug").absolutePath)
            // 교차 플랫폼 기준 저장소(Rust·iOS 테스트와 같은 파일).
            it.systemProperty("fixtures.dir", rootProject.file("../../fixtures").absolutePath)
            // 둘 다 Gradle 밖에서 바뀌므로 입력으로 알려야 Rust·기준 파일만 바뀌었을 때도 테스트가 다시 돈다.
            it.inputs.files(fileTree(rootProject.file("../../target/debug")) { include("libmobile_bridge.*") })
                .withPropertyName("hostCore")
            it.inputs.dir(rootProject.file("../../fixtures/store")).withPropertyName("storeFixture")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

// release에서 테스트 ID가 그대로면 알린다(빌드는 막지 않는다: 입력 기준선 측정도 release로 한다).
gradle.taskGraph.whenReady {
    if (allTasks.any { it.name.contains("Release") } && !hasRealAdmob) {
        logger.warn("경고: release 빌드가 AdMob 테스트 ID를 쓴다. local.properties에 admob.appId·admob.rewardedUnitId를 둘 다 넣어야 한다.")
    }
    if (allTasks.any { it.name.contains("Release") } && !hasReleaseKey) {
        logger.warn("경고: release 빌드를 debug 키로 서명한다. 출시용은 key.properties가 있어야 한다(android-release-setup).")
    }
    // 모델(약 96MB)은 버전 관리 밖이라 빠뜨린 채 출시용 AAB를 만들기 쉽다. 그러면 「AI로 만들기」가 모델 없음만 띄우므로 막는다.
    // 파일 목록은 scripts/bundle_dm_models.sh의 FILES와 맞춘다.
    if (allTasks.any { it.name == "bundleRelease" }) {
        val dmDir = file("src/main/assets/dm")
        val missing = listOf("dm_encoder_wfp16.tflite", "dm_decoder_b32_f16_wfp16.tflite", "persistent.bin", "seg_unet.tflite")
            .filterNot { File(dmDir, it).isFile }
        if (missing.isNotEmpty()) {
            throw GradleException("AI 모델이 없다: ${missing.joinToString()} (scripts/bundle_dm_models.sh로 assets/dm에 복사한다)")
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.18.0")
    implementation("androidx.activity:activity-ktx:1.13.0")
    implementation("androidx.ink:ink-authoring:1.0.0")
    implementation("androidx.ink:ink-brush:1.0.0")
    implementation("androidx.ink:ink-strokes:1.0.0")
    implementation("androidx.ink:ink-rendering:1.0.0")
    // 네이티브 원본(StrokeInputBatch 인코딩)
    implementation("androidx.ink:ink-storage:1.0.0")
    // UniFFI Kotlin 바인딩
    implementation("net.java.dev.jna:jna:5.19.1@aar")
    // 기기 안 AI 생성(`DmFontGenerator`). litert 2.x의 Interpreter.Options에는 addDelegate가 없어 GPU 위임(litert-gpu 1.4.x)과 맞는 1.4.x를 쓴다.
    implementation("com.google.ai.edge.litert:litert:1.4.2")
    implementation("com.google.ai.edge.litert:litert-gpu:1.4.2")
    implementation("com.google.ai.edge.litert:litert-gpu-api:1.4.2")

    // 보상형 광고(AI 생성 중 보여 준다)
    implementation("com.google.android.gms:play-services-ads:25.5.0")

    testImplementation("junit:junit:4.13.2")
    // 호스트 JVM용 JNA(aar에는 데스크톱 네이티브가 없다)
    testImplementation("net.java.dev.jna:jna:5.19.1")
    // 기준 저장소 기대값(expected.json) 읽기. android.jar의 org.json은 JVM 테스트에서 동작하지 않는다.
    testImplementation("com.google.code.gson:gson:2.14.0")
}
