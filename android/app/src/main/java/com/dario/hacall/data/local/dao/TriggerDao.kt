package com.dario.hacall.data.local.dao

import androidx.room.*
import com.dario.hacall.data.local.entity.TriggerEntity
import kotlinx.coroutines.flow.Flow

@Dao
interface TriggerDao {
    @Query("SELECT * FROM triggers ORDER BY name ASC")
    fun getAllTriggers(): Flow<List<TriggerEntity>>

    @Query("SELECT * FROM triggers WHERE enabled = 1")
    fun getEnabledTriggers(): Flow<List<TriggerEntity>>

    @Query("SELECT * FROM triggers WHERE id = :id")
    suspend fun getTriggerById(id: String): TriggerEntity?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertTrigger(trigger: TriggerEntity)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insertTriggers(triggers: List<TriggerEntity>)

    @Update
    suspend fun updateTrigger(trigger: TriggerEntity)

    @Query("UPDATE triggers SET enabled = :enabled, updatedAt = :timestamp WHERE id = :id")
    suspend fun setTriggerEnabled(id: String, enabled: Boolean, timestamp: Long = System.currentTimeMillis())

    @Delete
    suspend fun deleteTrigger(trigger: TriggerEntity)

    @Query("DELETE FROM triggers WHERE id = :id")
    suspend fun deleteTriggerById(id: String)
}
