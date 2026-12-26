package com.dario.hacall.ui.car

import android.content.Context
import androidx.car.app.CarContext
import androidx.car.app.Screen
import androidx.car.app.model.Action
import androidx.car.app.model.CarColor
import androidx.car.app.model.CarIcon
import androidx.car.app.model.MessageTemplate
import androidx.car.app.model.Template
import androidx.core.graphics.drawable.IconCompat
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelStore
import androidx.lifecycle.lifecycleScope
import com.dario.hacall.HACallApp
import com.dario.hacall.R
import com.dario.hacall.service.AnsweredCall
import com.dario.hacall.service.CallState
import com.dario.hacall.service.HACallConnectionManager
import com.dario.hacall.ui.call.ActiveCallUiEvent
import com.dario.hacall.ui.call.ActiveCallUiState
import com.dario.hacall.ui.call.ActiveCallViewModel
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.takeWhile
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** What the car screen shows: a message and either "Chiama casa" or "Riattacca". */
data class CarCallView(val message: String, val hangup: Boolean)

const val CAR_NOT_PAIRED = "Apri HA Voice Call sul telefono e collegalo a casa."

/** [placed]: the call this screen placed; [answered]: any call in progress (e.g. an answered incoming one). */
fun carCallView(placed: ActiveCallUiState?, answered: AnsweredCall?, notice: String?): CarCallView = when {
    placed != null -> CarCallView(
        when {
            placed.endMessage != null -> placed.endMessage
            placed.dialing -> "Chiamata in corso…"
            placed.connected -> "In linea con ${placed.personaName.ifBlank { placed.title }}"
            else -> "Connessione…"
        },
        hangup = placed.callState != CallState.DISCONNECTED
    )
    answered != null -> CarCallView("In linea con ${answered.title.ifBlank { "casa" }}", hangup = true)
    else -> CarCallView(notice ?: "Parla con l'assistente di casa.", hangup = false)
}

/**
 * Places the call with the same [ActiveCallViewModel] as the phone's call screen (backend route,
 * ringback, audio service), so the phone can stay locked in a pocket. Used by both car entry
 * points; [scope] is on the main thread and [onChange] runs after every change of [view].
 */
class CarCaller(private val context: Context, private val scope: CoroutineScope, private val onChange: () -> Unit) {
    // Clearing this store ends a call still being placed, like closing the phone's call screen.
    private val store = ViewModelStore()
    private var call: ActiveCallViewModel? = null
    private var placed: ActiveCallUiState? = null
    private var answered: AnsweredCall? = null
    private var notice: String? = null

    val view: CarCallView get() = carCallView(placed, answered, notice)

    init {
        // Dispatched, not immediate: onChange must not run before the owner has finished creating this.
        scope.launch(Dispatchers.Main) {
            HACallConnectionManager.answeredCall.collect { answered = it; onChange() }
        }
    }

    fun close() = store.clear()

    fun callHome() {
        if (call != null || answered != null) return
        val vm = ViewModelProvider(store, ViewModelProvider.NewInstanceFactory())[ActiveCallViewModel::class.java]
        call = vm
        scope.launch {
            // The device key may touch the Keystore: read it off the main thread.
            if (withContext(Dispatchers.IO) { HACallApp.userPreferences.deviceKey } == null) {
                reset(CAR_NOT_PAIRED)
                return@launch
            }
            vm.initializeOutgoing()
            try {
                vm.uiState.takeWhile { !it.finish }.collect { placed = it; onChange() }
            } finally {
                reset(null)
            }
        }
    }

    fun hangUp() {
        val vm = call
        if (vm != null) {
            vm.onEvent(ActiveCallUiEvent.EndCall)
        } else {
            answered?.let { HACallConnectionManager.endActiveCall(context, it.callId) }
        }
    }

    private fun reset(message: String?) {
        store.clear()
        call = null
        placed = null
        notice = message
        onChange()
    }
}

/** Android Auto shows this Car App Library screen only when the app comes from Play; see [CallHomeMediaService]. */
class CallHomeScreen(carContext: CarContext) : Screen(carContext) {
    private val caller = CarCaller(carContext, lifecycleScope, ::invalidate)

    init {
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onDestroy(owner: LifecycleOwner) = caller.close()
        })
    }

    override fun onGetTemplate(): Template {
        val view = caller.view
        val action = if (view.hangup) {
            Action.Builder()
                .setTitle("Riattacca")
                .setIcon(icon(R.drawable.ic_call_end))
                .setBackgroundColor(CarColor.RED)
                .setOnClickListener(caller::hangUp)
                .build()
        } else {
            Action.Builder()
                .setTitle("Chiama casa")
                .setIcon(icon(R.drawable.ic_call))
                .setBackgroundColor(CarColor.GREEN)
                .setOnClickListener(caller::callHome)
                .build()
        }
        return MessageTemplate.Builder(view.message)
            .setTitle("Chiama casa")
            .setHeaderAction(Action.APP_ICON)
            .addAction(action)
            .build()
    }

    private fun icon(res: Int) = CarIcon.Builder(IconCompat.createWithResource(carContext, res)).build()
}
