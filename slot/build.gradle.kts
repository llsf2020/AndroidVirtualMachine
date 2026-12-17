// Slot APKs (docs/avm/SLOTS.md): one companion package per isolated instance,
// so the host kernel puts each instance under its own uid. Flavors differ only
// in applicationId and label.
plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.ktlint)
}

val slotCount = 4

android {
    namespace = "org.androidvirtualmachine.slot"
    compileSdk = 37

    defaultConfig {
        applicationId = "org.androidvirtualmachine.slot"
        minSdk = 28
        targetSdk = 37
        versionCode = 1
        versionName = "0.1.0-alpha"
    }

    flavorDimensions += "slot"
    productFlavors {
        for (n in 1..slotCount) {
            create("slot$n") {
                dimension = "slot"
                // org.androidvirtualmachine.slot1, slot2, ... (a suffix would get a
                // leading dot, and a package segment may not start with a digit)
                applicationId = "org.androidvirtualmachine.slot$n"
                resValue("string", "slot_label", "AVM slot $n")
                buildConfigField("int", "SLOT_NUMBER", "$n")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
        debug {
            // Pairs with the app's org.androidvirtualmachine.debug
            applicationIdSuffix = ".debug"
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        aidl = true
        buildConfig = true
        resValues = true
    }
}

ktlint {
    version.set("1.5.0")
    android.set(true)
    outputToConsole.set(true)
    ignoreFailures.set(false)
}
