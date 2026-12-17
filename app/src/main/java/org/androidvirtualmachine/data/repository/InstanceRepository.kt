package org.androidvirtualmachine.data.repository

import javax.inject.Inject
import javax.inject.Singleton
import kotlinx.coroutines.flow.Flow
import org.androidvirtualmachine.data.models.VMInstance
import org.androidvirtualmachine.data.models.VMStatus

@Singleton
class InstanceRepository @Inject constructor(private val dao: VMInstanceDao) {
    fun observeAll(): Flow<List<VMInstance>> = dao.observeAll()

    suspend fun getById(id: String): VMInstance? = dao.getById(id)

    suspend fun save(instance: VMInstance) = dao.insert(instance)

    suspend fun update(instance: VMInstance) = dao.update(instance)

    suspend fun updateStatus(id: String, status: VMStatus) = dao.updateStatus(id, status)

    suspend fun touchLastUsed(id: String) = dao.updateLastUsed(id)

    suspend fun resetAllStatuses() = dao.resetAllStatuses()

    suspend fun delete(instance: VMInstance) = dao.delete(instance)

    suspend fun deleteById(id: String) = dao.deleteById(id)
}
