plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "com.h4ndr3x.inkline"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.h4ndr3x.inkline"
        minSdk = 34
        targetSdk = 36
        versionCode = 1
        versionName = "0.1.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
    }
}

// The golden files are shared with the PC (PROTOCOL.md 8). As an input they make
// Gradle run the tests again when only a golden file has changed.
val fixtures = rootDir.resolve("../fixtures")
val pc = rootDir.resolve("../pc")
tasks.withType<Test>().configureEach {
    inputs.dir(fixtures).withPathSensitivity(PathSensitivity.RELATIVE)
    systemProperty("inkline.fixtures", fixtures.path)
    // RealPcTest starts the PC's side from here.
    inputs.files(fileTree(pc.resolve("inkline")) { include("**/*.py") }, pc.resolve("config.toml"))
        .withPathSensitivity(PathSensitivity.RELATIVE)
    systemProperty("inkline.pc", pc.path)
}

dependencies {
    implementation("androidx.core:core-ktx:1.18.0")
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation(platform("androidx.compose:compose-bom:2025.05.00"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.graphics:graphics-core:1.0.4")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")

    testImplementation("junit:junit:4.13.2")

    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test:core-ktx:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
}
