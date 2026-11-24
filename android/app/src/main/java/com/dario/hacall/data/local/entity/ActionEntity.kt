package com.dario.hacall.data.local.entity

import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "actions")
data class ActionEntity(
    @PrimaryKey val id: String,
    val name: String,
    val domain: String,
    val service: String,
    val targetEntities: List<String> = emptyList(),
    val defaultServiceDataJson: String = "{}",
    val requiresConfirmation: Boolean = true,
    val description: String = ""
)
