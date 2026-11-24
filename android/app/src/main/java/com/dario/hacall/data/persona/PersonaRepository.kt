package com.dario.hacall.data.persona

import com.dario.hacall.network.PersonaDto
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption

const val MAX_PERSONAS = 20
const val MAX_NAME_LEN = 60
const val TEMP_IMAGE_SUFFIX = ".tmp.jpg"

class PersonaValidationException(message: String) : Exception(message)

class PersonaRepository(private val dao: PersonaDao) {

    // One lock for every read-check-write: ViewModel and the FCM thread both get here.
    private val lock = Mutex()

    fun observeAll(): Flow<List<PersonaEntity>> = dao.observeAll()

    /** Creates the default "Casa" persona when the table is empty. */
    suspend fun ensureDefault() = lock.withLock { ensureDefaultLocked() }

    private suspend fun ensureDefaultLocked() {
        if (dao.count() == 0) {
            dao.upsert(
                PersonaEntity(
                    id = java.util.UUID.randomUUID().toString(),
                    name = "Casa", aiName = "Casa", tone = "informale", isDefault = true
                )
            )
        }
    }

    /** Never null: unknown/null id falls back to the default persona. Repairs 0 or >1 defaults. */
    suspend fun forCall(personaId: String?): PersonaEntity = lock.withLock {
        personaId?.let { dao.getById(it) }?.let { return@withLock it }
        ensureDefaultLocked()
        val all = dao.getAll()
        val defaults = all.filter { it.isDefault }
        if (defaults.size == 1) return@withLock defaults[0]
        val keep = defaults.firstOrNull() ?: all.first()
        dao.setOnlyDefault(keep.id)
        keep.copy(isDefault = true)
    }

    suspend fun save(p: PersonaEntity) = lock.withLock {
        val name = p.name.trim()
        val aiName = p.aiName.trim()
        if (name.isEmpty() || aiName.isEmpty()) throw PersonaValidationException("Nome e nome AI sono obbligatori")
        if (name.length > MAX_NAME_LEN || aiName.length > MAX_NAME_LEN) {
            throw PersonaValidationException("Nome troppo lungo (massimo $MAX_NAME_LEN caratteri)")
        }
        if (p.tone != "informale" && p.tone != "formale") throw PersonaValidationException("Tono non valido")
        val existing = dao.getById(p.id)
        val count = dao.count()
        if (existing == null && count >= MAX_PERSONAS) throw PersonaValidationException("Massimo $MAX_PERSONAS persone")
        // Exactly one default: the current default can't be un-defaulted, only replaced.
        val makeDefault = p.isDefault || existing?.isDefault == true || count == 0
        val image = p.imagePath?.let { promoteTempImage(it, p.id) }
        dao.upsert(p.copy(name = name, aiName = aiName, imagePath = image, isDefault = makeDefault))
        if (makeDefault) dao.setOnlyDefault(p.id)
    }

    /** A freshly picked photo lives in <id>.tmp.jpg until Save moves it onto <id>.jpg. */
    private fun promoteTempImage(path: String, id: String): String {
        if (!path.endsWith(TEMP_IMAGE_SUFFIX)) return path
        val tmp = File(path)
        val dest = File(tmp.parentFile, "$id.jpg")
        if (!tmp.exists()) return if (dest.exists()) dest.absolutePath else path
        Files.move(tmp.toPath(), dest.toPath(), StandardCopyOption.REPLACE_EXISTING)
        return dest.absolutePath
    }

    suspend fun delete(id: String) = lock.withLock {
        val p = dao.getById(id) ?: return@withLock
        if (p.isDefault) throw PersonaValidationException("Imposta un'altra persona come predefinita prima di eliminarla")
        dao.delete(id)
        p.imagePath?.let { File(it).delete() }
    }

    /** Payload for PUT /api/personas (no image/ringtone). */
    suspend fun toDtos(): List<PersonaDto> = lock.withLock {
        ensureDefaultLocked()
        dao.getAll().map { PersonaDto(it.id, it.name, it.aiName, it.tone, it.voiceProfile, it.isDefault) }
    }
}
