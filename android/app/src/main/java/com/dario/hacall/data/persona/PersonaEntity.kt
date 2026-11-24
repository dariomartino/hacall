package com.dario.hacall.data.persona

import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "personas")
data class PersonaEntity(
    @PrimaryKey val id: String,
    val name: String,
    val aiName: String,
    /** "informale" | "formale" */
    val tone: String = "informale",
    val voiceProfile: String? = null,
    /**
     * App-private file (filesDir/personas): other processes, including the notification
     * shade, cannot read it. Build notification icons in-process with
     * Icon/IconCompat.createWithBitmap, never from this path or a URI.
     */
    val imagePath: String? = null,
    val ringtoneUri: String? = null,
    val urgentRingtoneUri: String? = null,
    val vibrate: Boolean = true,
    val isDefault: Boolean = false
)
