"""Preconfigured trigger rules for Dario's Home Assistant environment."""

from typing import List
from src.models import (
    ActionDefinition,
    AIPromptTemplate,
    ConditionOperator,
    Priority,
    TriggerCondition,
    TriggerRule,
)


def get_dario_preconfigured_triggers() -> List[TriggerRule]:
    """Returns the 8 preconfigured triggers tailored to Dario's live Home Assistant entities."""
    triggers: List[TriggerRule] = []

    # 1. Gree AC running while away
    triggers.append(
        TriggerRule(
            id="gree_ac_away",
            name="Climatizzatori Gree Accesi Fuori Casa",
            description="Avvisa se un climatizzatore Gree è rimasto acceso quando Dario è fuori casa da oltre 10 minuti",
            priority=Priority.HIGH,
            cooldown_seconds=1800,
            conditions=[
                TriggerCondition(
                    entity_id="climate.gree_ac_sala_sala",
                    operator=ConditionOperator.NEQ,
                    value="off",
                ),
                TriggerCondition(
                    entity_id="person.dario",
                    operator=ConditionOperator.NEQ,
                    value="home",
                    for_seconds=600,
                ),
            ],
            prompt_template=AIPromptTemplate(
                system_prompt="Sei l'assistente vocale di Dario. Sei attento all'efficienza energetica e parli in modo sintetico e cordiale in italiano.",
                user_prompt_template="Ciao Dario, ho notato che sei fuori casa da oltre 10 minuti ma i climatizzatori sono ancora accesi: {active_ac_list}. Vuoi che li spenga tutti o imposti la modalità economica?",
                available_actions=["climate.turn_off", "climate.set_temperature"],
            ),
            allowed_actions=[
                ActionDefinition(
                    id="gree_turn_off_all",
                    name="Spegni Clima Accesi",
                    service="climate.turn_off",
                    target_entities=[
                        "climate.cucina_gree_ac_cucina_kitchen",
                        "climate.gree_ac_letto_letto",
                        "climate.gree_ac_sala_sala",
                        "climate.gree_ac_studio_studio",
                    ],
                    requires_confirmation=False,
                ),
                ActionDefinition(
                    id="gree_set_eco",
                    name="Imposta Modalità Eco",
                    service="climate.set_temperature",
                    service_data={"temperature": 26.0},
                    target_entities=[
                        "climate.cucina_gree_ac_cucina_kitchen",
                        "climate.gree_ac_letto_letto",
                        "climate.gree_ac_sala_sala",
                        "climate.gree_ac_studio_studio",
                    ],
                    requires_confirmation=False,
                ),
            ],
        )
    )

    # 2. Alarmo disarmed while away
    triggers.append(
        TriggerRule(
            id="alarmo_disarmed_away",
            name="Allarme Casa / Garage Disarmato Fuori Casa",
            description="Avvisa se l'allarme Casa o Garage è disarmato quando Dario è fuori casa da oltre 30 minuti",
            priority=Priority.HIGH,
            cooldown_seconds=3600,
            conditions=[
                TriggerCondition(
                    entity_id="alarm_control_panel.casa",
                    operator=ConditionOperator.EQ,
                    value="disarmed",
                ),
                TriggerCondition(
                    entity_id="person.dario",
                    operator=ConditionOperator.NEQ,
                    value="home",
                    for_seconds=1800,
                ),
            ],
            prompt_template=AIPromptTemplate(
                system_prompt="Sei l'assistente di sicurezza di Dario. Comunica con chiarezza che l'antifurto non è inserito. Chiedi conferma verbale prima di attivare l'allarme.",
                user_prompt_template="Ciao Dario, sei fuori casa da mezz'ora ma l'allarme di {unarmed_zones} risulta ancora disarmato. Vuoi che inserisca l'allarme Totale?",
                available_actions=["alarm_control_panel.arm_away"],
            ),
            allowed_actions=[
                ActionDefinition(
                    id="alarmo_arm_away_casa",
                    name="Inserisci Allarme Totale Casa",
                    service="alarm_control_panel.arm_away",
                    target_entities=["alarm_control_panel.casa"],
                    requires_confirmation=True,
                ),
                ActionDefinition(
                    id="alarmo_arm_away_garage",
                    name="Inserisci Allarme Totale Garage",
                    service="alarm_control_panel.arm_away",
                    target_entities=["alarm_control_panel.garage"],
                    requires_confirmation=True,
                ),
                ActionDefinition(
                    id="alarmo_arm_away_all",
                    name="Inserisci Entrambi gli Allarmi",
                    service="alarm_control_panel.arm_away",
                    target_entities=["alarm_control_panel.casa", "alarm_control_panel.garage"],
                    requires_confirmation=True,
                ),
            ],
        )
    )

    # 3. Covers open at night / rain
    triggers.append(
        TriggerRule(
            id="covers_open_rain_or_night",
            name="Serrande Aperte con Pioggia o di Notte",
            description="Avvisa se le serrande sono rimaste aperte quando il sole è sotto l'orizzonte",
            priority=Priority.MEDIUM,
            cooldown_seconds=1800,
            conditions=[
                TriggerCondition(
                    entity_id="cover.serranda_sala_grande",
                    operator=ConditionOperator.EQ,
                    value="open",
                ),
                TriggerCondition(
                    entity_id="sun.sun",
                    operator=ConditionOperator.EQ,
                    value="below_horizon",
                ),
            ],
            prompt_template=AIPromptTemplate(
                system_prompt="Sei l'assistente per la gestione delle aperture della casa di Dario.",
                user_prompt_template="Ciao Dario, ho notato che la serranda della sala grande è aperta ed è {cause_description}. Vuoi che chiuda tutte le serrande adesso?",
                available_actions=["cover.close_cover"],
            ),
            allowed_actions=[
                ActionDefinition(
                    id="close_all_covers",
                    name="Chiudi Tutte le Serrande",
                    service="cover.close_cover",
                    target_entities=[
                        "group.tutte_le_serrande",
                        "cover.serranda_bgrande",
                        "cover.serranda_bpiccolo",
                        "cover.serranda_cucina_balcone",
                        "cover.serranda_cucina_finestra",
                        "cover.serranda_cucina_piccola",
                        "cover.serranda_letto_finestra",
                        "cover.serranda_letto_piccola",
                        "cover.serranda_ospiti",
                        "cover.serranda_ripostiglio",
                        "cover.serranda_sala_grande",
                    ],
                    requires_confirmation=False,
                )
            ],
        )
    )

    # 4. Laundry cycle finished
    triggers.append(
        TriggerRule(
            id="laundry_cycle_finished",
            name="Lavatrice / Lavasciuga Ciclo Terminato",
            description="Notifica vocale al termine del ciclo di lavaggio/asciugatura",
            priority=Priority.LOW,
            cooldown_seconds=3600,
            conditions=[
                TriggerCondition(
                    entity_id="input_select.fase_lavasciuga",
                    operator=ConditionOperator.EQ,
                    value="Finito",
                ),
            ],
            prompt_template=AIPromptTemplate(
                system_prompt="Sei l'assistente domestico di Dario. Notifica in tono amichevole e rilassato il termine del bucato.",
                user_prompt_template="Ciao Dario! La lavasciuga ha terminato il ciclo. Ricordati di stendere o ritirare i vestiti quando ti è comodo.",
                available_actions=["input_select.select_option"],
            ),
            allowed_actions=[
                ActionDefinition(
                    id="laundry_set_off",
                    name="Imposta Lavatrice Spenta",
                    service="input_select.select_option",
                    service_data={"option": "Spenta"},
                    target_entities=["input_select.fase_lavasciuga"],
                    requires_confirmation=False,
                )
            ],
        )
    )

    # 5. Thermostats active with window open
    triggers.append(
        TriggerRule(
            id="thermostats_window_open",
            name="Termosifoni Attivi con Finestra Aperta",
            description="Avvisa se il termosifone è attivo mentre la finestra è aperta da oltre 15 minuti",
            priority=Priority.MEDIUM,
            cooldown_seconds=1800,
            conditions=[
                TriggerCondition(
                    entity_id="climate.termosifone_sala",
                    operator=ConditionOperator.IN,
                    value=["heat", "auto"],
                ),
                TriggerCondition(
                    entity_id="cover.serranda_cucina_finestra",
                    operator=ConditionOperator.EQ,
                    value="open",
                    for_seconds=900,
                ),
            ],
            prompt_template=AIPromptTemplate(
                system_prompt="Sei l'assistente energetico di Dario. Segnala tempestivamente lo spreco di calore.",
                user_prompt_template="Ciao Dario, la finestra in sala è aperta da oltre 15 minuti mentre il termosifone è attivo. Vuoi che spenga la valvola termostatica?",
                available_actions=["climate.turn_off", "climate.set_temperature"],
            ),
            allowed_actions=[
                ActionDefinition(
                    id="thermostat_turn_off_sala",
                    name="Spegni Termosifone Sala",
                    service="climate.turn_off",
                    target_entities=["climate.termosifone_sala"],
                    requires_confirmation=False,
                ),
                ActionDefinition(
                    id="thermostat_set_eco_sala",
                    name="Imposta Antigelo Sala (16°C)",
                    service="climate.set_temperature",
                    service_data={"temperature": 16.0},
                    target_entities=["climate.termosifone_sala"],
                    requires_confirmation=False,
                ),
            ],
        )
    )

    # 6. Night motion while sleeping
    triggers.append(
        TriggerRule(
            id="night_motion_sleep_mode",
            name="Movimento Notturno Imprevisto (Modalità Dormo)",
            description="Allarme critico per movimento rilevato mentre la modalità Dormo è attiva",
            priority=Priority.CRITICAL,
            cooldown_seconds=300,
            conditions=[
                TriggerCondition(
                    entity_id="input_boolean.hup_dormo",
                    operator=ConditionOperator.EQ,
                    value="on",
                ),
                TriggerCondition(
                    entity_id="binary_sensor.motion_corridoio_xiaomi_occupancy",
                    operator=ConditionOperator.EQ,
                    value="on",
                ),
            ],
            prompt_template=AIPromptTemplate(
                system_prompt="ALLERTA DI SICUREZZA NOTTURNA: Sei l'assistente di guardia di Dario. Mantieni la calma ma sii incisivo.",
                user_prompt_template="ATTENZIONE Dario! È stato rilevato un movimento in {detected_room} alle {detected_time} mentre la modalità Dormo è attiva. Vuoi che accenda le luci del corridoio o attivi l'allarme sonoro?",
                available_actions=["light.turn_on", "alarm_control_panel.trigger"],
            ),
            allowed_actions=[
                ActionDefinition(
                    id="emergency_lights_on",
                    name="Accendi Luci Notturne",
                    service="light.turn_on",
                    target_entities=["light.corridoio", "light.sala"],
                    requires_confirmation=False,
                ),
                ActionDefinition(
                    id="alarmo_trigger_siren",
                    name="Attiva Sirena Allarme",
                    service="alarm_control_panel.trigger",
                    target_entities=["alarm_control_panel.casa"],
                    requires_confirmation=True,
                ),
            ],
        )
    )

    # 7. Irrigation active during rain
    triggers.append(
        TriggerRule(
            id="irrigation_rain_predicted",
            name="Irrigazione Piante con Pioggia Prevista",
            description="Avvisa se l'irrigazione è attiva o programmata mentre piove",
            priority=Priority.MEDIUM,
            cooldown_seconds=7200,
            conditions=[
                TriggerCondition(
                    entity_id="binary_sensor.irrigazione_piante_nord_valve_work_state",
                    operator=ConditionOperator.EQ,
                    value="on",
                ),
                TriggerCondition(
                    entity_id="binary_sensor.pioggia_rilevata",
                    operator=ConditionOperator.EQ,
                    value="on",
                ),
            ],
            prompt_template=AIPromptTemplate(
                system_prompt="Sei l'assistente giardinaggio di Dario. Previeni lo spreco d'acqua e l'eccesso di irrigazione.",
                user_prompt_template="Ciao Dario! È attiva l'irrigazione delle piante nord ma è prevista o in corso pioggia. Vuoi che la interrompa?",
                available_actions=["switch.turn_off"],
            ),
            allowed_actions=[
                ActionDefinition(
                    id="irrigation_stop_all",
                    name="Interrompi Irrigazione",
                    service="switch.turn_off",
                    target_entities=[
                        "switch.irrigazione_piante_nord",
                        "switch.irrigazione_piante_sud",
                    ],
                    requires_confirmation=True,
                )
            ],
        )
    )

    # 8. Kumquat flood alarm
    triggers.append(
        TriggerRule(
            id="kumquat_flood_alarm",
            name="Allarme Allagamento Vaso Kumquat",
            description="Allarme critico per allagamento rilevato dal sensore del vaso Kumquat",
            priority=Priority.CRITICAL,
            cooldown_seconds=120,
            conditions=[
                TriggerCondition(
                    entity_id="binary_sensor.antiallagamento_vaso_kumquat_alarm_1",
                    operator=ConditionOperator.EQ,
                    value="on",
                    for_seconds=0,
                ),
            ],
            prompt_template=AIPromptTemplate(
                system_prompt="ALLARME CRITICO ALLAGAMENTO: Sei il sistema salvavita per le perdite d'acqua della casa di Dario.",
                user_prompt_template="EMERGENZA ALLAGAMENTO! Il sensore del vaso Kumquat ha rilevato acqua sul pavimento! Vuoi che chiuda immediatamente l'elettrovalvola generale dell'acqua?",
                available_actions=["switch.turn_off"],
            ),
            allowed_actions=[
                ActionDefinition(
                    id="shutoff_main_water",
                    name="Chiudi Elettrovalvola Generale Acqua",
                    service="switch.turn_off",
                    target_entities=["switch.elettrovalvola_generale"],
                    requires_confirmation=True,
                )
            ],
        )
    )

    return triggers
