package com.dario.hacall.data.local

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.TypeConverters
import com.dario.hacall.data.local.dao.ActionDao
import com.dario.hacall.data.local.dao.CallHistoryDao
import com.dario.hacall.data.local.dao.TriggerDao
import com.dario.hacall.data.persona.PersonaDao
import com.dario.hacall.data.persona.PersonaEntity
import com.dario.hacall.data.local.entity.ActionEntity
import com.dario.hacall.data.local.entity.CallRecordEntity
import com.dario.hacall.data.local.entity.TriggerEntity

@Database(
    entities = [TriggerEntity::class, ActionEntity::class, CallRecordEntity::class, PersonaEntity::class],
    version = 2,
    exportSchema = false
)
@TypeConverters(Converters::class)
abstract class AppDatabase : RoomDatabase() {
    abstract fun triggerDao(): TriggerDao
    abstract fun actionDao(): ActionDao
    abstract fun callHistoryDao(): CallHistoryDao
    abstract fun personaDao(): PersonaDao

    companion object {
        @Volatile
        private var INSTANCE: AppDatabase? = null

        fun getInstance(context: Context): AppDatabase {
            return INSTANCE ?: synchronized(this) {
                INSTANCE ?: Room.databaseBuilder(
                    context.applicationContext,
                    AppDatabase::class.java,
                    "ha_call_database"
                ).fallbackToDestructiveMigration().build().also { INSTANCE = it }
            }
        }
    }
}
