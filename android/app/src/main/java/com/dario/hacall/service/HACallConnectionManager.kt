package com.dario.hacall.service

import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow

sealed interface CallEvent {
    data class Answered(val callId: String) : CallEvent
    data class Rejected(val callId: String) : CallEvent
    data class Disconnected(val callId: String) : CallEvent
    data class HoldChanged(val callId: String, val isHold: Boolean) : CallEvent
    data class AudioStateChanged(val isMuted: Boolean, val route: Int) : CallEvent
}

object HACallConnectionManager {
    private val _activeConnection = MutableStateFlow<HACallConnection?>(null)
    val activeConnection: StateFlow<HACallConnection?> = _activeConnection.asStateFlow()

    private val _callEvents = MutableSharedFlow<CallEvent>(extraBufferCapacity = 64)
    val callEvents: SharedFlow<CallEvent> = _callEvents.asSharedFlow()

    fun setActiveConnection(connection: HACallConnection?) {
        _activeConnection.value = connection
    }

    fun getActiveConnection(): HACallConnection? = _activeConnection.value

    fun notifyCallAnswered(callId: String) {
        _callEvents.tryEmit(CallEvent.Answered(callId))
    }

    fun notifyCallRejected(callId: String) {
        _callEvents.tryEmit(CallEvent.Rejected(callId))
        if (_activeConnection.value?.callId == callId) {
            _activeConnection.value = null
        }
    }

    fun notifyCallDisconnected(callId: String) {
        _callEvents.tryEmit(CallEvent.Disconnected(callId))
        if (_activeConnection.value?.callId == callId) {
            _activeConnection.value = null
        }
    }

    fun notifyCallHoldChanged(callId: String, isHold: Boolean) {
        _callEvents.tryEmit(CallEvent.HoldChanged(callId, isHold))
    }

    fun notifyAudioStateChanged(isMuted: Boolean, route: Int) {
        _callEvents.tryEmit(CallEvent.AudioStateChanged(isMuted, route))
    }

    fun endActiveCall() {
        _activeConnection.value?.onDisconnect()
    }

    fun answerActiveCall() {
        _activeConnection.value?.onAnswer()
    }

    fun rejectActiveCall() {
        _activeConnection.value?.onReject()
    }
}
