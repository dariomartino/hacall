# Preserve Room database entities and DAOs
-keep class * extends androidx.room.RoomDatabase
-keep @androidx.room.Entity class * { *; }
-keep @androidx.room.Dao interface * { *; }

# Preserve serialization models and WebSocket message contracts
-keepclassmembers class com.dario.hacall.network.models.** { *; }
-keepattributes *Annotation*,Signature,InnerClasses,EnclosingMethod

# Preserve Telecom ConnectionService and FCM Service
-keep public class com.dario.hacall.service.** extends android.telecom.ConnectionService
-keep public class com.dario.hacall.service.** extends com.google.firebase.messaging.FirebaseMessagingService
