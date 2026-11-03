import java.net.URI

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "com.jarvis.assistant"
    compileSdk = 35

    val androidRemoteExecution = providers.gradleProperty("jarvisAndroidRemoteExecution")
        .orElse("false")
        .get()
        .toBooleanStrict()
    val jarvisBaseUrl = providers.gradleProperty("jarvisBaseUrl")
        .orElse("http://10.0.2.2:5000")
        .get()
        .trimEnd('/')
    val parsedJarvisBaseUrl = runCatching {
        URI(jarvisBaseUrl)
    }.getOrNull()
    val configuredHost = parsedJarvisBaseUrl?.host?.lowercase()
    val configuredPort = parsedJarvisBaseUrl?.port ?: -1
    // DNS hostnames are case-insensitive and a trailing root dot is equivalent.
    val isProductionBackend = configuredHost?.trimEnd('.') == "jarvis-assistant-f5tw.onrender.com"
    val validDnsHost = configuredHost != null && Regex(
        "^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:[.](?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?))*$"
    ).matches(configuredHost)
    val validAuthority = parsedJarvisBaseUrl != null &&
        parsedJarvisBaseUrl.rawAuthority.equals(
            if (configuredPort == -1) configuredHost
            else "$configuredHost:$configuredPort",
            ignoreCase = true
        )
    val isHttps = parsedJarvisBaseUrl?.scheme.equals("https", ignoreCase = true)
    val isApprovedLocalHttp = parsedJarvisBaseUrl?.scheme.equals("http", ignoreCase = true) &&
        configuredHost in setOf("10.0.2.2", "127.0.0.1", "localhost")
    require(
        parsedJarvisBaseUrl != null &&
            (isHttps || isApprovedLocalHttp) &&
            validDnsHost &&
            !isProductionBackend &&
            validAuthority &&
            configuredPort in -1..65535 &&
            configuredPort != 0 &&
            parsedJarvisBaseUrl.rawPath.isNullOrEmpty() &&
            parsedJarvisBaseUrl.rawQuery == null &&
            parsedJarvisBaseUrl.rawFragment == null &&
            parsedJarvisBaseUrl.rawUserInfo == null
    ) { "jarvisBaseUrl must be a valid HTTPS origin or an approved local HTTP origin." }

    // Release signing is opt-in and must be supplied through the build environment.
    // No keystore or signing password is stored in this repository.
    val releaseStoreFile = providers.environmentVariable("JARVIS_RELEASE_STORE_FILE").orNull
    val releaseStorePassword = providers.environmentVariable("JARVIS_RELEASE_STORE_PASSWORD").orNull
    val releaseKeyAlias = providers.environmentVariable("JARVIS_RELEASE_KEY_ALIAS").orNull
    val releaseKeyPassword = providers.environmentVariable("JARVIS_RELEASE_KEY_PASSWORD").orNull
    val releaseSigningValues = listOf(
        releaseStoreFile, releaseStorePassword, releaseKeyAlias, releaseKeyPassword
    )
    val releaseSigningConfigured = releaseSigningValues.all { !it.isNullOrBlank() }
    val releaseSigningPartiallyConfigured = releaseSigningValues.any { !it.isNullOrBlank() }

    if (releaseSigningPartiallyConfigured && !releaseSigningConfigured) {
        throw GradleException(
            "Incomplete JARVIS release signing configuration. Supply all four JARVIS_RELEASE_* environment variables."
        )
    }

    signingConfigs {
        if (releaseSigningConfigured) {
            create("release") {
                storeFile = file(requireNotNull(releaseStoreFile))
                storePassword = requireNotNull(releaseStorePassword)
                keyAlias = requireNotNull(releaseKeyAlias)
                keyPassword = requireNotNull(releaseKeyPassword)
            }
        }
    }

    defaultConfig {
        buildConfigField("String", "JARVIS_BASE_URL", "\"$jarvisBaseUrl\"")
        buildConfigField("boolean", "JARVIS_ANDROID_REMOTE_EXECUTION", androidRemoteExecution.toString())
        applicationId = "com.jarvis.assistant"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"
    }

    buildTypes {
        getByName("release") {
            // Never fall back to debug signing for a release build.
            if (releaseSigningConfigured) {
                signingConfig = signingConfigs.getByName("release")
            } else {
                signingConfig = null
            }
        }
    }

    // Reject every release task in the resolved task graph when no external
    // signing identity is configured. Checking only command-line task names
    // would miss indirect release tasks reached through aggregate tasks such
    // as "build".
    gradle.taskGraph.whenReady {
        if (!releaseSigningConfigured && allTasks.any { task ->
                task.path.startsWith(":app:") &&
                    task.name.contains("release", ignoreCase = true)
            }) {
            throw GradleException(
                "Release builds are disabled until all JARVIS_RELEASE_* signing environment variables are configured."
            )
        }
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.webkit:webkit:1.12.1")
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.activity:activity-compose:1.10.0")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.work:work-runtime-ktx:2.10.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    testImplementation("junit:junit:4.13.2")
    debugImplementation("androidx.compose.ui:ui-tooling")
}
