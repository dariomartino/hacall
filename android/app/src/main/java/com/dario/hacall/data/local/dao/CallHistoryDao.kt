package com.dario.hacall.data.local.dao

import androidx.room.*
import com.dario.hacall.data.local.entity.CallRecordEntity
import kotlinx.coroutines.flow.Flow

@Dao
interface CallHistoryDao {
    @Query("SELECT * FROM call_history ORDER BY initiatedAt DESC")
    fun getAllCalls(): Flow<List<CallRecordEntity>>

    @Query("SELECT * FROM call_history ORDER BY initiatedAt DESC LIMIT :limit OFFSET :offset")
    fun getCallsPaged(limit: Int, offset: Int): Flow<List<CallRecordEntity>>

    @Query("SELECT * FROM call_history WHERE callId = :callId")
    suspend fun getCallById(callId: String): CallRecordEntity?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertCall(call: CallRecordEntity)

    @Query("UPDATE call_history SET durationSeconds = :duration, status = :status, transcriptJson = :transcriptJson, executedActionsJson = :actionsJson WHERE callId = :callId")
    suspend fun updateCallCompletion(callId: String, duration: Int, status: String, transcriptJson: String, actionsJson: String)

    @Query("DELETE FROM call_history WHERE callId = :callId")
    suspend fun deleteCall(callId: String)

    @Query("DELETE FROM call_history")
    suspend fun clearHistory()
}
