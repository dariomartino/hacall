package com.dario.hacall.data

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.dario.hacall.data.local.AppDatabase
import com.dario.hacall.data.local.Converters
import com.dario.hacall.data.local.dao.ActionDao
import com.dario.hacall.data.local.dao.CallHistoryDao
import com.dario.hacall.data.local.dao.TriggerDao
import com.dario.hacall.data.local.entity.ActionEntity
import com.dario.hacall.data.local.entity.CallRecordEntity
import com.dario.hacall.data.local.entity.TriggerEntity
import com.google.common.truth.Truth.assertThat
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class RoomDatabaseTest {

    private lateinit var db: AppDatabase
    private lateinit var triggerDao: TriggerDao
    private lateinit var actionDao: ActionDao
    private lateinit var callHistoryDao: CallHistoryDao

    @Before
    fun setup() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        db = Room.inMemoryDatabaseBuilder(context, AppDatabase::class.java)
            .allowMainThreadQueries()
            .build()
        triggerDao = db.triggerDao()
        actionDao = db.actionDao()
        callHistoryDao = db.callHistoryDao()
    }

    @After
    fun tearDown() {
        db.close()
    }

    @Test
    fun testTriggerDaoCrud() = runBlocking {
        val trigger = TriggerEntity(
            id = "rule_clima_sala",
            name = "Clima Sala Acceso",
            description = "Spegne clima se nessuno in casa",
            enabled = true,
            priority = "high",
            entityId = "climate.cucina_gree_ac_cucina_kitchen",
            conditionType = "state",
            operator = "neq",
            conditionValue = "off",
            forSeconds = 600,
            allowedActions = listOf("climate.turn_off", "climate.set_temperature")
        )

        triggerDao.insertTrigger(trigger)

        val retrieved = triggerDao.getTriggerById("rule_clima_sala")
        assertThat(retrieved).isNotNull()
        assertThat(retrieved?.name).isEqualTo("Clima Sala Acceso")
        assertThat(retrieved?.priority).isEqualTo("high")
        assertThat(retrieved?.allowedActions).containsExactly("climate.turn_off", "climate.set_temperature")

        // Test update enable toggle
        triggerDao.setTriggerEnabled("rule_clima_sala", false)
        val disabled = triggerDao.getTriggerById("rule_clima_sala")
        assertThat(disabled?.enabled).isFalse()

        // Test list query
        val all = triggerDao.getAllTriggers().first()
        assertThat(all).hasSize(1)

        val enabledOnly = triggerDao.getEnabledTriggers().first()
        assertThat(enabledOnly).isEmpty()

        // Test delete
        triggerDao.deleteTriggerById("rule_clima_sala")
        assertThat(triggerDao.getTriggerById("rule_clima_sala")).isNull()
    }

    @Test
    fun testActionDaoCrud() = runBlocking {
        val action = ActionEntity(
            id = "climate.turn_off",
            name = "Spegni Clima",
            domain = "climate",
            service = "turn_off",
            targetEntities = listOf("climate.sala", "climate.cucina"),
            defaultServiceDataJson = "{}",
            requiresConfirmation = true,
            description = "Spegne il climatizzatore selezionato"
        )

        actionDao.insertAction(action)

        val retrieved = actionDao.getActionById("climate.turn_off")
        assertThat(retrieved).isNotNull()
        assertThat(retrieved?.name).isEqualTo("Spegni Clima")
        assertThat(retrieved?.targetEntities).contains("climate.sala")

        val actions = actionDao.getAllActions().first()
        assertThat(actions).hasSize(1)

        actionDao.deleteAction(action)
        assertThat(actionDao.getActionById("climate.turn_off")).isNull()
    }

    @Test
    fun testCallHistoryDaoCrud() = runBlocking {
        val record = CallRecordEntity(
            callId = "call-abc-123",
            triggerRuleId = "rule_clima_sala",
            triggerTitle = "Clima Sala Acceso",
            durationSeconds = 0,
            status = "RINGING",
            aiProvider = "gemini",
            transcriptJson = "[]",
            executedActionsJson = "[]"
        )

        callHistoryDao.insertCall(record)
        val loaded = callHistoryDao.getCallById("call-abc-123")
        assertThat(loaded).isNotNull()
        assertThat(loaded?.status).isEqualTo("RINGING")

        // Update completion
        val transcript = """[{"sender":"user","text":"Spegni tutto"},{"sender":"assistant","text":"Clima spento"}]"""
        val executedActions = """[{"service":"climate.turn_off","status":"success"}]"""
        callHistoryDao.updateCallCompletion(
            callId = "call-abc-123",
            duration = 42,
            status = "COMPLETED",
            transcriptJson = transcript,
            actionsJson = executedActions
        )

        val completed = callHistoryDao.getCallById("call-abc-123")
        assertThat(completed?.durationSeconds).isEqualTo(42)
        assertThat(completed?.status).isEqualTo("COMPLETED")
        assertThat(completed?.transcriptJson).contains("Spegni tutto")

        val allCalls = callHistoryDao.getAllCalls().first()
        assertThat(allCalls).hasSize(1)

        callHistoryDao.clearHistory()
        assertThat(callHistoryDao.getAllCalls().first()).isEmpty()
    }

    @Test
    fun testConvertersRoundtrip() {
        val converters = Converters()
        val list = listOf("item1", "item2", "item_special_äöü")
        val json = converters.fromStringList(list)
        assertThat(json).contains("item1")

        val deserialized = converters.toStringList(json)
        assertThat(deserialized).containsExactlyElementsIn(list).inOrder()

        val emptyJson = converters.toStringList("")
        assertThat(emptyJson).isEmpty()

        val nullJson = converters.toStringList(null)
        assertThat(nullJson).isEmpty()
    }
}
