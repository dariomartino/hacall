package com.dario.hacall.service

import android.content.Context
import android.content.Intent
import android.net.Uri
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

data class Alert(
    val requestId: String,
    val title: String,
    val context: String,
    val level: String,
    val canHandle: Boolean,
    val links: List<Link> = emptyList()
)

/** A notification button that opens an app or a URI; it never touches the call or the request. */
data class Link(val title: String, val uri: String)

private val LEVELS = setOf("info", "normale", "urgente")
private const val MAX_LINKS = 2

/** Null for missing request_id/title or an unknown level. */
fun parseAlert(data: Map<String, String>): Alert? {
    val requestId = data["request_id"]?.takeIf { it.isNotBlank() } ?: return null
    val title = data["title"]?.takeIf { it.isNotBlank() } ?: return null
    val level = data["level"]?.takeIf { it in LEVELS } ?: return null
    return Alert(requestId, title, data["context"].orEmpty(), level, data["can_handle"] == "1", parseLinks(data["links"]))
}

/** The `links` push field (JSON list of {title, uri}); bad entries are skipped, bad JSON gives none. */
fun parseLinks(json: String?): List<Link> {
    val array = try {
        json?.let { Json.parseToJsonElement(it) } as? JsonArray
    } catch (e: Exception) {
        null
    } ?: return emptyList()
    return array.mapNotNull { e ->
        val o = e as? JsonObject ?: return@mapNotNull null
        val title = (o["title"] as? JsonPrimitive)?.takeIf { it.isString }?.content?.trim()
        val uri = (o["uri"] as? JsonPrimitive)?.takeIf { it.isString }?.content?.trim()
        if (title.isNullOrEmpty() || uri.isNullOrEmpty()) null else Link(title, uri)
    }.take(MAX_LINKS)
}

/** Package name of an `app://<package>` link (HA companion convention); null for any other URI. */
fun appPackage(uri: String): String? =
    uri.takeIf { it.startsWith("app://") }?.removePrefix("app://")?.takeIf { it.isNotBlank() }

/** Intent to start for [link], or null when its app is not installed. */
fun linkIntent(context: Context, link: Link): Intent? {
    val intent = appPackage(link.uri)?.let { context.packageManager.getLaunchIntentForPackage(it) ?: return null }
        ?: Intent(Intent.ACTION_VIEW, Uri.parse(link.uri))
    return intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
}
