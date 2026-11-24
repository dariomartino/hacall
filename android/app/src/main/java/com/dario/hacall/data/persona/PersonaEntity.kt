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
    val imagePath: String? = null,
    val ringtoneUri: String? = null,
    val urgentRingtoneUri: String? = null,
    val vibrate: Boolean = true,
    val isDefault: Boolean = false
)
