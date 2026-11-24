package com.dario.hacall.ui.triggers

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.dario.hacall.HACallApp
import com.dario.hacall.data.local.dao.ActionDao
import com.dario.hacall.data.local.dao.TriggerDao
import com.dario.hacall.data.local.entity.ActionEntity
import com.dario.hacall.data.local.entity.TriggerEntity
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.util.UUID

data class TriggerListUiState(
    val triggers: List<TriggerEntity> = emptyList(),
    val filteredTriggers: List<TriggerEntity> = emptyList(),
    val searchQuery: String = "",
    val selectedPriorityFilter: String? = null,
    val isLoading: Boolean = false,
    val feedbackMessage: String? = null,
    val errorMessage: String? = null
)

data class TriggerWizardUiState(
    val currentStep: Int = 1,
    val triggerId: String? = null,
    // Step 1: Entity
    val selectedEntityId: String = "",
    val availablePresetEntities: List<String> = listOf(
        "climate.cucina_gree_ac",
        "climate.salotto_gree_ac",
        "climate.camera_gree_ac",
        "climate.studio_gree_ac",
        "alarm_control_panel.alarmo_casa",
        "alarm_control_panel.alarmo_garage",
        "cover.serranda_salotto",
        "cover.serranda_cucina",
        "input_select.lavatrice_status",
        "binary_sensor.kumquat_flood_sensor",
        "binary_sensor.night_motion_sensor",
        "switch.giardino_irrigation"
    ),
    // Step 2: Condition
    val conditionType: String = "state", // state, numeric, template
    val operator: String = "eq", // eq, neq, gt, lt, gte, lte
    val conditionValue: String = "on",
    // Step 3: Duration & Priority
    val forSeconds: Int = 600,
    val priority: String = "high",
    val activeHoursStart: String? = null,
    val activeHoursEnd: String? = null,
    // Step 4: AI Prompts
    val triggerName: String = "",
    val description: String = "",
    val systemPrompt: String = "Sei l'assistente vocale HA. Comunica in modo chiaro, conciso e sicuro con Dario.",
    val userPromptTemplate: String = "Il dispositivo {entity} è nello stato {state} da {duration}. Chiedi se intervenire.",
    // Step 5: Allowed Actions
    val availableActions: List<ActionEntity> = emptyList(),
    val selectedActionIds: Set<String> = emptySet(),
    // Validation & Flow
    val isStepValid: Boolean = true,
    val isSaving: Boolean = false,
    val saveSuccess: Boolean = false,
    val errorMessage: String? = null
)

class TriggerViewModel(
    private val triggerDao: TriggerDao = HACallApp.database.triggerDao(),
    private val actionDao: ActionDao = HACallApp.database.actionDao()
) : ViewModel() {

    // --- List State ---
    private val _searchQuery = MutableStateFlow("")
    private val _priorityFilter = MutableStateFlow<String?>(null)
    private val _listFeedback = MutableStateFlow<String?>(null)
    private val _listError = MutableStateFlow<String?>(null)

    val listUiState: StateFlow<TriggerListUiState> = combine(
        triggerDao.getAllTriggers(),
        _searchQuery,
        _priorityFilter,
        _listFeedback,
        _listError
    ) { triggers, query, priority, feedback, error ->
        val filtered = triggers.filter { trigger ->
            val matchesQuery = query.isBlank() ||
                    trigger.name.contains(query, ignoreCase = true) ||
                    trigger.entityId.contains(query, ignoreCase = true) ||
                    trigger.description.contains(query, ignoreCase = true)
            val matchesPriority = priority == null || trigger.priority.equals(priority, ignoreCase = true)
            matchesQuery && matchesPriority
        }
        TriggerListUiState(
            triggers = triggers,
            filteredTriggers = filtered,
            searchQuery = query,
            selectedPriorityFilter = priority,
            feedbackMessage = feedback,
            errorMessage = error
        )
    }.stateIn(
        scope = viewModelScope,
        started = SharingStarted.Eagerly,
        initialValue = TriggerListUiState()
    )

    // --- Wizard State ---
    private val _wizardUiState = MutableStateFlow(TriggerWizardUiState())
    val wizardUiState: StateFlow<TriggerWizardUiState> = _wizardUiState.asStateFlow()

    init {
        // Load available actions for wizard step 5
        viewModelScope.launch {
            actionDao.getAllActions().collect { actions ->
                _wizardUiState.update { it.copy(availableActions = actions) }
            }
        }
    }

    // --- List Event Handlers ---
    fun onSearchQueryChanged(query: String) {
        _searchQuery.value = query
    }

    fun onPriorityFilterSelected(priority: String?) {
        _priorityFilter.value = priority
    }

    fun onToggleTrigger(triggerId: String, enabled: Boolean) {
        viewModelScope.launch {
            triggerDao.setTriggerEnabled(triggerId, enabled)
            _listFeedback.value = "Trigger ${if (enabled) "abilitato" else "disabilitato"}"
        }
    }

    fun onDeleteTrigger(triggerId: String) {
        viewModelScope.launch {
            triggerDao.deleteTriggerById(triggerId)
            _listFeedback.value = "Trigger eliminato"
        }
    }

    fun onTestTrigger(triggerId: String) {
        viewModelScope.launch {
            _listFeedback.value = "Test chiamata inviato per trigger $triggerId"
        }
    }

    fun clearListFeedback() {
        _listFeedback.value = null
    }

    // --- Wizard Event Handlers ---
    fun initWizard(triggerId: String? = null) {
        if (triggerId != null) {
            viewModelScope.launch {
                val existing = triggerDao.getTriggerById(triggerId)
                if (existing != null) {
                    _wizardUiState.update {
                        it.copy(
                            currentStep = 1,
                            triggerId = existing.id,
                            selectedEntityId = existing.entityId,
                            conditionType = existing.conditionType,
                            operator = existing.operator,
                            conditionValue = existing.conditionValue,
                            forSeconds = existing.forSeconds,
                            priority = existing.priority,
                            activeHoursStart = existing.activeHoursStart,
                            activeHoursEnd = existing.activeHoursEnd,
                            triggerName = existing.name,
                            description = existing.description,
                            systemPrompt = existing.systemPrompt,
                            userPromptTemplate = existing.userPromptTemplate,
                            selectedActionIds = existing.allowedActions.toSet(),
                            saveSuccess = false,
                            errorMessage = null
                        )
                    }
                    validateCurrentStep()
                }
            }
        } else {
            _wizardUiState.update {
                TriggerWizardUiState(availableActions = it.availableActions)
            }
            validateCurrentStep()
        }
    }

    fun setStep(step: Int) {
        if (step in 1..5) {
            _wizardUiState.update { it.copy(currentStep = step) }
            validateCurrentStep()
        }
    }

    fun nextStep() {
        validateCurrentStep()
        val current = _wizardUiState.value.currentStep
        if (_wizardUiState.value.isStepValid && current < 5) {
            _wizardUiState.update { it.copy(currentStep = current + 1) }
            validateCurrentStep()
        }
    }

    fun previousStep() {
        val current = _wizardUiState.value.currentStep
        if (current > 1) {
            _wizardUiState.update { it.copy(currentStep = current - 1) }
            validateCurrentStep()
        }
    }

    fun updateSelectedEntity(entityId: String) {
        _wizardUiState.update { it.copy(selectedEntityId = entityId) }
        validateCurrentStep()
    }

    fun updateCondition(type: String, operator: String, value: String) {
        _wizardUiState.update {
            it.copy(
                conditionType = type,
                operator = operator,
                conditionValue = value
            )
        }
        validateCurrentStep()
    }

    fun updateDurationAndPriority(seconds: Int, priority: String, startHours: String?, endHours: String?) {
        _wizardUiState.update {
            it.copy(
                forSeconds = seconds.coerceAtLeast(0),
                priority = priority,
                activeHoursStart = startHours,
                activeHoursEnd = endHours
            )
        }
        validateCurrentStep()
    }

    fun updatePrompts(name: String, description: String, system: String, userTemplate: String) {
        _wizardUiState.update {
            it.copy(
                triggerName = name,
                description = description,
                systemPrompt = system,
                userPromptTemplate = userTemplate
            )
        }
        validateCurrentStep()
    }

    fun insertPromptToken(token: String) {
        _wizardUiState.update {
            it.copy(userPromptTemplate = it.userPromptTemplate + " " + token)
        }
    }

    fun toggleActionSelection(actionId: String) {
        _wizardUiState.update { state ->
            val set = state.selectedActionIds.toMutableSet()
            if (set.contains(actionId)) set.remove(actionId) else set.add(actionId)
            state.copy(selectedActionIds = set)
        }
    }

    private fun validateCurrentStep() {
        val state = _wizardUiState.value
        val isValid = when (state.currentStep) {
            1 -> state.selectedEntityId.isNotBlank()
            2 -> state.conditionValue.isNotBlank()
            3 -> state.forSeconds >= 0
            4 -> state.triggerName.isNotBlank() && state.userPromptTemplate.isNotBlank()
            5 -> true // Actions can be empty or optional
            else -> false
        }
        _wizardUiState.update { it.copy(isStepValid = isValid) }
    }

    fun saveTrigger() {
        val state = _wizardUiState.value
        if (state.triggerName.isBlank() || state.selectedEntityId.isBlank()) {
            _wizardUiState.update { it.copy(errorMessage = "Compila tutti i campi obbligatori") }
            return
        }

        viewModelScope.launch {
            _wizardUiState.update { it.copy(isSaving = true) }
            val trigger = TriggerEntity(
                id = state.triggerId ?: UUID.randomUUID().toString(),
                name = state.triggerName,
                description = state.description,
                enabled = true,
                priority = state.priority,
                entityId = state.selectedEntityId,
                conditionType = state.conditionType,
                operator = state.operator,
                conditionValue = state.conditionValue,
                forSeconds = state.forSeconds,
                systemPrompt = state.systemPrompt,
                userPromptTemplate = state.userPromptTemplate,
                allowedActions = state.selectedActionIds.toList(),
                activeHoursStart = state.activeHoursStart,
                activeHoursEnd = state.activeHoursEnd
            )
            triggerDao.insertTrigger(trigger)
            _wizardUiState.update { it.copy(isSaving = false, saveSuccess = true) }
        }
    }

    fun resetSaveSuccess() {
        _wizardUiState.update { it.copy(saveSuccess = false) }
    }
}
