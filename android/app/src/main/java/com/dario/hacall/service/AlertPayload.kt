package com.dario.hacall.service

data class Alert(
    val requestId: String,
    val title: String,
    val context: String,
    val level: String,
    val canHandle: Boolean
)

private val LEVELS = setOf("info", "normale", "urgente")

/** Null for missing request_id/title or an unknown level. */
fun parseAlert(data: Map<String, String>): Alert? {
    val requestId = data["request_id"]?.takeIf { it.isNotBlank() } ?: return null
    val title = data["title"]?.takeIf { it.isNotBlank() } ?: return null
    val level = data["level"]?.takeIf { it in LEVELS } ?: return null
    return Alert(requestId, title, data["context"].orEmpty(), level, data["can_handle"] == "1")
}
