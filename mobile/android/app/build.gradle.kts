plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }
android {
    namespace = "cn.personalmemory.companion"
    compileSdk = 35
    defaultConfig { applicationId = "cn.personalmemory.mobile"; minSdk = 26; targetSdk = 35; versionCode = 4; versionName = "0.2.2" }
    signingConfigs {
        create("privateRelease") {
            val path=System.getenv("PM_ANDROID_KEYSTORE")
            if(!path.isNullOrBlank()) {
                storeFile=file(path);storePassword=System.getenv("PM_ANDROID_SIGNING_PASSWORD")
                keyAlias="personal-memory-mobile";keyPassword=System.getenv("PM_ANDROID_SIGNING_PASSWORD")
            }
        }
    }
    buildTypes { getByName("release") { signingConfig=signingConfigs.getByName("privateRelease");isMinifyEnabled=false } }
    buildFeatures { buildConfig = true }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
    testOptions { unitTests.isReturnDefaultValues = true }
}
dependencies { testImplementation("junit:junit:4.13.2"); testImplementation("org.json:json:20240303") }
