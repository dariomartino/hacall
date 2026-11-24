package com.dario.hacall.data.persona

import androidx.room.*
import kotlinx.coroutines.flow.Flow

@Dao
interface PersonaDao {
    @Query("SELECT * FROM personas ORDER BY isDefault DESC, name COLLATE NOCASE ASC")
    fun observeAll(): Flow<List<PersonaEntity>>

    @Query("SELECT * FROM personas ORDER BY isDefault DESC, name COLLATE NOCASE ASC")
    suspend fun getAll(): List<PersonaEntity>

    @Query("SELECT * FROM personas WHERE id = :id")
    suspend fun getById(id: String): PersonaEntity?

    @Query("SELECT * FROM personas WHERE isDefault = 1 LIMIT 1")
    suspend fun getDefault(): PersonaEntity?

    @Query("SELECT COUNT(*) FROM personas")
    suspend fun count(): Int

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(persona: PersonaEntity)

    /** One atomic statement: exactly one row ends up as default. */
    @Query("UPDATE personas SET isDefault = (id = :id)")
    suspend fun setOnlyDefault(id: String)

    @Query("DELETE FROM personas WHERE id = :id")
    suspend fun delete(id: String)
}
