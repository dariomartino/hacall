package com.dario.hacall.data.persona

import com.dario.hacall.network.PersonaDto
import kotlinx.coroutines.flow.Flow
import java.io.File

const val MAX_PERSONAS = 20
const val MAX_NAME_LEN = 60

class PersonaValidationException(message: String) : Exception(message)

class PersonaRepository(private val dao: PersonaDao) {

    fun observeAll(): Flow<List<PersonaEntity>> = dao.observeAll()

    /** Creates the default "Casa" persona when the table is empty. */
    suspend fun ensureDefault() {
        if (dao.count() == 0) {
            dao.upsert(
                PersonaEntity(
                    id = java.util.UUID.randomUUID().toString(),
                    name = "Casa", aiName = "Casa", tone = "informale", isDefault = true
                )
            )
        }
    }

    /** Never null: unknown/null id falls back to the default persona. */
    suspend fun forCall(personaId: String?): PersonaEntity {
        personaId?.let { dao.getById(it) }?.let { return it }
        ensureDefault()
        return dao.getDefault() ?: dao.getAll().first().also { dao.setOnlyDefault(it.id) }.copy(isDefault = true)
    }

    suspend fun save(p: PersonaEntity) {
        val name = p.name.trim()
        val aiName = p.aiName.trim()
        if (name.isEmpty() || aiName.isEmpty()) throw PersonaValidationException("Nome e nome AI sono obbligatori")
        if (name.length > MAX_NAME_LEN || aiName.length > MAX_NAME_LEN) {
            throw PersonaValidationException("Nome troppo lungo (massimo $MAX_NAME_LEN caratteri)")
        }
        if (p.tone != "informale" && p.tone != "formale") throw PersonaValidationException("Tono non valido")
        val existing = dao.getById(p.id)
        if (existing == null && dao.count() >= MAX_PERSONAS) {
            throw PersonaValidationException("Massimo $MAX_PERSONAS persone")
        }
        // Exactly one default: the current default can't be un-defaulted, only replaced.
        val makeDefault = p.isDefault || existing?.isDefault == true || dao.count() == 0
        dao.upsert(p.copy(name = name, aiName = aiName, isDefault = makeDefault))
        if (makeDefault) dao.setOnlyDefault(p.id)
    }

    suspend fun delete(id: String) {
        val p = dao.getById(id) ?: return
        if (p.isDefault) throw PersonaValidationException("Imposta un'altra persona come predefinita prima di eliminarla")
        dao.delete(id)
        p.imagePath?.let { File(it).delete() }
    }

    /** Payload for PUT /api/personas (no image/ringtone). */
    suspend fun toDtos(): List<PersonaDto> {
        ensureDefault()
        return dao.getAll().map { PersonaDto(it.id, it.name, it.aiName, it.tone, it.voiceProfile, it.isDefault) }
    }
}
