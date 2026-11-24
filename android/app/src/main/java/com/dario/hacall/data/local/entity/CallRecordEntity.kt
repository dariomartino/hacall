package com.dario.hacall.data.local.entity

import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "call_history")
data class CallRecordEntity(
    @PrimaryKey val callId: String,
    val triggerRuleId: String? = null,
    val triggerTitle: String,
    val initiatedAt: Long = System.currentTimeMillis(),
    val durationSeconds: Int = 0,
    val status: String, // "COMPLETED", "REJECTED", "MISSED", "FAILED"
    val aiProvider: String = "gemini",
    val transcriptJson: String = "[]",
    val executedActionsJson: String = "[]",
    val errorMessage: String? = null
)
