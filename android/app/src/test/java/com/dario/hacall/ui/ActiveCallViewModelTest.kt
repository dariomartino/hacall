package com.dario.hacall.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelStore
import com.dario.hacall.audio.CallAudioEngine
import com.dario.hacall.audio.PcmSink
import com.dario.hacall.audio.PcmSource
import com.dario.hacall.network.CallSocket
import com.dario.hacall.network.BackendException
import com.dario.hacall.service.AnsweredCall
import com.dario.hacall.service.CallEvent
import com.dario.hacall.service.CallState
import com.dario.hacall.ui.call.ActiveCallUiEvent
import com.dario.hacall.ui.call.ActiveCallViewModel
import com.dario.hacall.ui.call.CallLine
import com.dario.hacall.ui.call.PersonaView
import com.dario.hacall.ui.call.Ringback
import com.dario.hacall.ui.call.priorityBadge
import com.google.common.truth.Truth.assertThat
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
@OptIn(ExperimentalCoroutinesApi::class)
class ActiveCallViewModelTest {

    private class Source : PcmSource { override fun frames(): Flow<ByteArray> = emptyFlow() }
    private class Sink : PcmSink {
        override fun start() {}
        override fun write(pcm: ByteArray) {}
        override fun clear() {}
        override fun stop() {}
    }
    private class Socket : CallSocket {
        lateinit var listener: CallSocket.Listener
        val texts = mutableListOf<String>()
        override fun open(listener: CallSocket.Listener) { this.listener = listener }
        override fun send(text: String) = true.also { texts += text }
        override fun send(bytes: ByteArray) = true
        override fun close() {}
    }

    private val engines = MutableStateFlow<CallAudioEngine?>(null)
    private val events = MutableSharedFlow<CallEvent>(extraBufferCapacity = 16)
    private val speaker = mutableListOf<Boolean>()
    private lateinit var socket: Socket
    private var ringing = true

    @Before fun setup() { Dispatchers.setMain(StandardTestDispatcher()) }
    @After fun tearDown() { Dispatchers.resetMain() }

    private fun vm() = ActiveCallViewModel(
        engines = engines,
        callEvents = events,
        setSpeaker = { speaker += it },
        loadPersona = { PersonaView("Maria", null) },
        closeDelayMs = 2000,
        isRinging = { ringing }
    )

    private fun TestScope.engine(callId: String = "c1"): CallAudioEngine {
        val e = CallAudioEngine(backgroundScope, { Socket().also { socket = it } }, Source(), Sink(), callId)
        e.start("https://ha.example.com", callId, "tok")
        runCurrent()
        engines.value = e
        return e
    }

    private fun send(json: String) = socket.listener.onText(json)

    private fun TestScope.activeVm(): ActiveCallViewModel {
        engines.value = null // the holder clears the previous call's engine
        val vm = vm()
        vm.initializeCall("c1", isIncoming = false, title = "Allarme", personaId = "p1")
        engine()
        runCurrent()
        send("""{"type":"ready","call_id":"c1","in_sample_rate":16000,"out_sample_rate":24000}""")
        runCurrent()
        return vm
    }

    @Test
    fun connectingUntilReadyThenConnected() = runTest {
        val vm = vm()
        vm.initializeCall("c1", isIncoming = false, personaId = "p1")
        engine(); runCurrent()
        assertThat(vm.uiState.value.connected).isFalse()
        send("""{"type":"ready","call_id":"c1","in_sample_rate":16000,"out_sample_rate":24000}""")
        runCurrent()
        assertThat(vm.uiState.value.connected).isTrue()
        assertThat(vm.uiState.value.personaName).isEqualTo("Maria")
    }

    @Test
    fun transcriptsAppended() = runTest {
        val vm = activeVm()
        send("""{"type":"transcript","role":"user","text":"Accendi","final":false}""")
        runCurrent()
        assertThat(vm.uiState.value.inProgress?.text).isEqualTo("Accendi")
        assertThat(vm.uiState.value.lines).isEmpty()
        send("""{"type":"transcript","role":"user","text":"Accendi la luce","final":true}""")
        send("""{"type":"transcript","role":"assistant","text":"Fatto","final":true}""")
        runCurrent()
        assertThat(vm.uiState.value.inProgress).isNull()
        assertThat(vm.uiState.value.lines.map { it.role to it.text }).containsExactly(
            CallLine.Role.USER to "Accendi la luce", CallLine.Role.ASSISTANT to "Fatto"
        ).inOrder()
    }

    @Test
    fun actionNeedsConfirmationShowsBanner() = runTest {
        val vm = activeVm()
        send("""{"type":"action","status":"needs_confirmation","service":"light.turn_on","entity_id":"light.x","message":"Accendo?"}""")
        runCurrent()
        assertThat(vm.uiState.value.needsConfirmation).isTrue()
        send("""{"type":"action","status":"executed","service":"light.turn_on","entity_id":"light.x","message":"Luce accesa"}""")
        runCurrent()
        assertThat(vm.uiState.value.needsConfirmation).isFalse()
        val last = vm.uiState.value.lines.last()
        assertThat(last.role).isEqualTo(CallLine.Role.ACTION)
        assertThat(last.text).isEqualTo("Luce accesa")
    }

    @Test
    fun endedReasonMappedToMessage() = runTest {
        val expected = mapOf(
            "ai_unavailable" to "Assistente non disponibile",
            "dropped" to "Chiamata interrotta",
            "error" to "Errore durante la chiamata",
            "timeout" to "Chiamata terminata per inattività",
            "expired" to "Chiamata scaduta",
            "completed" to "Chiamata terminata",
            "user" to "Chiamata terminata"
        )
        for ((reason, msg) in expected) {
            val vm = activeVm()
            send("""{"type":"hangup","reason":"$reason"}""")
            runCurrent()
            assertThat(vm.uiState.value.endMessage).isEqualTo(msg)
        }
    }

    @Test
    fun finishesAfterDelay() = runTest {
        val vm = activeVm()
        send("""{"type":"hangup","reason":"completed"}""")
        runCurrent()
        assertThat(vm.uiState.value.callState).isEqualTo(CallState.DISCONNECTED)
        assertThat(vm.uiState.value.finish).isFalse()
        advanceTimeBy(2100)
        assertThat(vm.uiState.value.finish).isTrue()
    }

    @Test
    fun muteGoesThroughEngineAndIsReflected() = runTest {
        val vm = activeVm()
        vm.onEvent(ActiveCallUiEvent.ToggleMute(true))
        runCurrent()
        assertThat(socket.texts).contains("""{"type":"mute","muted":true}""")
        assertThat(vm.uiState.value.isMuted).isTrue()
    }

    @Test
    fun speakerCallsHolderAndReflectsRoute() = runTest {
        val vm = activeVm()
        vm.onEvent(ActiveCallUiEvent.ToggleSpeakerphone(true))
        assertThat(speaker).containsExactly(true)
        assertThat(vm.uiState.value.isSpeakerphoneOn).isTrue()
        events.tryEmit(CallEvent.AudioStateChanged(false, android.telecom.CallAudioState.ROUTE_EARPIECE))
        runCurrent()
        assertThat(vm.uiState.value.isSpeakerphoneOn).isFalse()
    }

    @Test
    fun ringingCallEndedFromOutsideFinishes() = runTest {
        val vm = vm()
        vm.initializeCall("c1", isIncoming = true)
        runCurrent()
        events.tryEmit(CallEvent.Disconnected("other"))
        runCurrent()
        assertThat(vm.uiState.value.finish).isFalse()
        events.tryEmit(CallEvent.Rejected("c1"))
        runCurrent()
        assertThat(vm.uiState.value.finish).isTrue()
    }

    @Test
    fun reinitWithNewCallIdResetsState() = runTest {
        val vm = vm()
        vm.initializeCall("c1", isIncoming = true, title = "A", callToken = "t1")
        vm.initializeCall("c1", isIncoming = true, title = "ignored")
        assertThat(vm.uiState.value.title).isEqualTo("A")
        vm.initializeCall("c2", isIncoming = true, title = "B", callToken = "t2")
        assertThat(vm.uiState.value.callId).isEqualTo("c2")
        assertThat(vm.uiState.value.title).isEqualTo("B")
        assertThat(vm.uiState.value.callState).isEqualTo(CallState.RINGING)
    }

    @Test
    fun staleEndedEngineOfOtherCallIsIgnored() = runTest {
        engine("old")
        send("""{"type":"hangup","reason":"completed"}""")
        runCurrent()
        val vm = vm()
        vm.initializeCall("c1", isIncoming = false)
        runCurrent()
        assertThat(vm.uiState.value.callState).isEqualTo(CallState.ACTIVE)
        engine("c1")
        send("""{"type":"ready","call_id":"c1","in_sample_rate":16000,"out_sample_rate":24000}""")
        runCurrent()
        assertThat(vm.uiState.value.connected).isTrue()
        assertThat(vm.uiState.value.callState).isEqualTo(CallState.ACTIVE)
    }

    @Test
    fun ringingCallAlreadyGoneAtInitFinishes() = runTest {
        ringing = false
        val vm = vm()
        vm.initializeCall("c1", isIncoming = true)
        runCurrent()
        assertThat(vm.uiState.value.finish).isTrue()
    }

    @Test
    fun ringingShowsPersonaAndLevel() = runTest {
        val vm = vm()
        vm.initializeCall("c1", isIncoming = true, level = "urgente")
        runCurrent()
        assertThat(vm.uiState.value.callState).isEqualTo(CallState.RINGING)
        assertThat(vm.uiState.value.personaName).isEqualTo("Maria") // avatar/name loaded while ringing
        assertThat(vm.uiState.value.priority).isEqualTo("urgente")
        assertThat(priorityBadge("urgente").first).isEqualTo("URGENTE")
        assertThat(priorityBadge("info").first).isEqualTo("INFO")
        assertThat(priorityBadge("").first).isEqualTo("NORMALE")
    }

    // --- outgoing call ("Chiama casa") ---

    private class FakeRingback : Ringback {
        var rings = 0
        var stopped = false
        override fun ring(ms: Int) { rings++ }
        override fun stop() { stopped = true }
    }

    private val home = AnsweredCall("c9", "tok", "p1", "Chiamata di Dario")

    private val dialing = mutableListOf<String>()

    private fun TestScope.outVm(tone: FakeRingback, started: MutableList<AnsweredCall>, declined: MutableList<String>,
                                audioStarts: Boolean = true, place: suspend () -> AnsweredCall) = ActiveCallViewModel(
        engines = engines, callEvents = events, setSpeaker = {}, loadPersona = { PersonaView("Maria", null) },
        placeCall = place, ringback = { tone }, startAudio = { started += it; audioStarts },
        declineOutgoing = { declined += it },
        startDialing = { dialing += "start" }, stopDialing = { dialing += "stop" },
        processScope = backgroundScope
    )

    @Test
    fun outgoingRingsTwiceThenConnectsAudio() = runTest {
        val tone = FakeRingback(); val started = mutableListOf<AnsweredCall>()
        val vm = outVm(tone, started, mutableListOf()) { home }
        vm.initializeOutgoing()
        runCurrent()
        assertThat(dialing).containsExactly("start") // while the screen is visible, before the ringback ends
        assertThat(vm.uiState.value.dialing).isTrue()
        assertThat(vm.uiState.value.callState).isEqualTo(CallState.ACTIVE)
        assertThat(tone.rings).isEqualTo(1)
        assertThat(started).isEmpty()
        advanceTimeBy(6001)
        assertThat(tone.rings).isEqualTo(2)
        assertThat(tone.stopped).isTrue()
        assertThat(started).containsExactly(home)
        assertThat(vm.uiState.value.callId).isEqualTo("c9")
        assertThat(vm.uiState.value.dialing).isFalse()
        engine("c9"); runCurrent()
        send("""{"type":"ready","call_id":"c9","in_sample_rate":16000,"out_sample_rate":24000}""")
        runCurrent()
        assertThat(vm.uiState.value.connected).isTrue()
    }

    @Test
    fun outgoingFailureStopsToneShowsErrorAndCloses() = runTest {
        val tone = FakeRingback(); val started = mutableListOf<AnsweredCall>()
        val vm = outVm(tone, started, mutableListOf()) { delay(500); throw BackendException(409, "busy") }
        vm.initializeOutgoing()
        runCurrent()
        assertThat(tone.rings).isEqualTo(1)
        advanceTimeBy(501)
        assertThat(tone.stopped).isTrue()
        assertThat(vm.uiState.value.callState).isEqualTo(CallState.DISCONNECTED)
        assertThat(vm.uiState.value.endMessage).isEqualTo("Una chiamata è già in corso")
        assertThat(dialing).containsExactly("start", "stop")
        advanceTimeBy(2001)
        assertThat(vm.uiState.value.finish).isTrue()
        assertThat(started).isEmpty()
    }

    @Test
    fun hangupWhileDialingDeclinesTheCall() = runTest {
        val tone = FakeRingback(); val started = mutableListOf<AnsweredCall>(); val declined = mutableListOf<String>()
        val placed = CompletableDeferred<AnsweredCall>()
        val vm = outVm(tone, started, declined) { placed.await() }
        vm.initializeOutgoing()
        runCurrent()
        vm.onEvent(ActiveCallUiEvent.EndCall)
        runCurrent()
        assertThat(tone.stopped).isTrue()
        assertThat(vm.uiState.value.callState).isEqualTo(CallState.DISCONNECTED)
        placed.complete(home)
        runCurrent()
        assertThat(declined).containsExactly("c9")
        assertThat(started).isEmpty()
        assertThat(dialing).containsExactly("start", "stop")
    }

    @Test
    fun screenClosedWhileDialingStillDeclinesTheCall() = runTest {
        val tone = FakeRingback(); val started = mutableListOf<AnsweredCall>(); val declined = mutableListOf<String>()
        val placed = CompletableDeferred<AnsweredCall>()
        val store = ViewModelStore()
        val vm = outVm(tone, started, declined) { placed.await() }
        ViewModelProvider(store, object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T = vm as T
        })[ActiveCallViewModel::class.java]
        vm.initializeOutgoing()
        runCurrent()
        store.clear() // back pressed: viewModelScope is cancelled
        runCurrent()
        assertThat(tone.stopped).isTrue()
        placed.complete(home)
        runCurrent()
        assertThat(declined).containsExactly("c9")
        assertThat(started).isEmpty()
        assertThat(dialing).containsExactly("start", "stop")
    }

    @Test
    fun audioThatCannotStartDeclinesTheCall() = runTest {
        val declined = mutableListOf<String>()
        val vm = outVm(FakeRingback(), mutableListOf(), declined, audioStarts = false) { home }
        vm.initializeOutgoing()
        advanceTimeBy(6001)
        assertThat(declined).containsExactly("c9")
        assertThat(vm.uiState.value.callState).isEqualTo(CallState.DISCONNECTED)
        assertThat(vm.uiState.value.endMessage).isEqualTo("Errore durante la chiamata")
    }

    @Test
    fun secondOutgoingInitIsIgnored() = runTest {
        var placed = 0
        val vm = outVm(FakeRingback(), mutableListOf(), mutableListOf()) { placed++; home }
        vm.initializeOutgoing(); vm.initializeOutgoing()
        advanceTimeBy(6001)
        assertThat(placed).isEqualTo(1)
    }
}
