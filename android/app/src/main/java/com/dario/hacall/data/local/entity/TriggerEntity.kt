package com.dario.hacall.data.local.entity

import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "triggers")
data class TriggerEntity(
    @PrimaryKey val id: String,
    val name: String,
    val description: String = "",
    val enabled: Boolean = true,
    val priority: String = "high",
    val entityId: String,
    val conditionType: String = "state",
    val operator: String = "eq",
    val conditionValue: String = "",
    val forSeconds: Int = 0,
    val systemPrompt: String = "",
    val userPromptTemplate: String = "",
    val allowedActions: List<String> = emptyList(),
    val activeHoursStart: String? = null,
    val activeHoursEnd: String? = null,
    val lastTriggeredAt: Long? = null,
    val createdAt: Long = System.currentTimeMillis(),
    val updatedAt: Long = System.currentTimeMillis()
)
