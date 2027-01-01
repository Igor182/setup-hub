# Keep Kotlinx Serialization models
-keepattributes *Annotation*, InnerClasses
-dontnote kotlinx.serialization.AnnotationsKt
-keepclassmembers class kotlinx.serialization.json.** {
    *** Companion;
}
-keepclasseswithmembers class kotlinx.serialization.json.** {
    kotlinx.serialization.KSerializer serializer(...);
}
-keep,includedescriptorclasses class com.setuphub.luzes.data.**$$serializer { *; }
-keepclassmembers class com.setuphub.luzes.data.** {
    *** Companion;
}
-keepclasseswithmembers class com.setuphub.luzes.data.** {
    kotlinx.serialization.KSerializer serializer(...);
}
