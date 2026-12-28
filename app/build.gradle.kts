plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
}

fun quotedProperty(name: String, default: String = ""): String {
    val value = providers.gradleProperty(name).getOrElse(default).trim()
    require(value.none { it.isISOControl() }) { "Invalid control character in $name" }
    return "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"") + "\""
}

android {
    namespace = "com.example.aiguidance_bot"
    compileSdk = 35

    buildFeatures {
        buildConfig = true
    }

    defaultConfig {
        buildConfigField(
            "String",
            "WORKSHOP_BACKEND_URL",
            quotedProperty("workshopBackendUrl", "https://dazzling-endurance-huddle.ngrok-free.dev")
        )
        buildConfigField(
            "String",
            "PUBLIC_MAP_URL",
            quotedProperty("publicMapUrl", "https://asfailman.github.io/Workshop-2/")
        )
        buildConfigField(
            "String",
            "ROBOT_BRIDGE_URL",
            quotedProperty("robotBridgeUrl", "http://192.168.0.238")
        )
        // TODO: Set robotCameraUrl in gradle.properties once you have the robot camera stream URL.
        buildConfigField(
            "String",
            "ROBOT_CAMERA_URL",
            quotedProperty("robotCameraUrl", "")
        )
        buildConfigField("Boolean", "IS_ADMIN", "false")
        buildConfigField(
            "Boolean",
            "ROBOT_SIMULATION_MODE",
            providers.gradleProperty("robotSimulationMode").getOrElse("false").toBoolean().toString()
        )
        buildConfigField("String", "SPEECH_LOCALE", quotedProperty("speechLocale", "en-US"))
        applicationId = "com.example.aiguidance_bot"
        minSdk = 23
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    flavorDimensions += "role"
    productFlavors {
        create("user") {
            dimension = "role"
            buildConfigField("Boolean", "IS_ADMIN", "false")
        }
        create("admin") {
            dimension = "role"
            applicationIdSuffix = ".admin"
            versionNameSuffix = "-admin"
            buildConfigField("Boolean", "IS_ADMIN", "true")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    kotlinOptions {
        jvmTarget = "11"
    }
    androidResources {
        noCompress += listOf("tflite", "task")
    }
}

dependencies {
    implementation(libs.androidx.activity.ktx)
    implementation(libs.androidx.appcompat)
    implementation(libs.androidx.constraintlayout)
    implementation(libs.androidx.core.ktx)
    implementation(libs.material)
    implementation("androidx.recyclerview:recyclerview:1.3.2")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.7.3")
    implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.7.0")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.7.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.google.code.gson:gson:2.10.1")
    implementation("org.maplibre.gl:android-sdk:11.0.0")
    implementation("androidx.cardview:cardview:1.0.0")
    implementation("androidx.camera:camera-core:1.3.4")
    implementation("androidx.camera:camera-camera2:1.3.4")
    implementation("androidx.camera:camera-lifecycle:1.3.4")
    implementation("androidx.camera:camera-view:1.3.4")
    implementation("com.google.mediapipe:tasks-vision:0.10.14")
    implementation("com.google.ai.edge.litert:litert:1.0.1")
    implementation("com.google.zxing:core:3.5.3")
    testImplementation(libs.junit)
    testImplementation("org.json:json:20240303")
    androidTestImplementation(libs.androidx.espresso.core)
    androidTestImplementation(libs.androidx.junit)
}