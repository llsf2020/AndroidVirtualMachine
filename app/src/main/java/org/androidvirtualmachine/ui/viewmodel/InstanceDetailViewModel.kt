package org.androidvirtualmachine.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import java.io.IOException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import javax.inject.Inject
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import org.androidvirtualmachine.data.models.GuestResolution
import org.androidvirtualmachine.data.models.VMInstance
import org.androidvirtualmachine.data.models.VMStatus
import org.androidvirtualmachine.data.repository.AppPreferences
import org.androidvirtualmachine.data.repository.InstanceRepository
import org.androidvirtualmachine.domain.VineVMManager
import org.androidvirtualmachine.helper.SnapshotInfo

data class InstanceDetailUiState(val instance: VMInstance? = null, val diagnostics: String = "")

data class SnapshotsUiState(val items: List<SnapshotInfo> = emptyList(), val busy: String? = null, val message: String? = null)

@HiltViewModel
class InstanceDetailViewModel @Inject constructor(
    private val instanceRepo: InstanceRepository,
    private val vmManager: VineVMManager,
    prefs: AppPreferences,
) : ViewModel() {
    private val instanceIdFlow = MutableStateFlow("")
    private val diagnosticsFlow = MutableStateFlow("")

    // No grace period on uiState: sources are already-cached hot flows, so a rebuild on resubscribe is cheap
    val uiState: StateFlow<InstanceDetailUiState> = combine(
        instanceIdFlow,
        instanceRepo.observeAll(),
        diagnosticsFlow,
    ) { id, all, diagnostics ->
        InstanceDetailUiState(instance = all.find { it.id == id }, diagnostics = diagnostics)
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(), InstanceDetailUiState())

    fun load(id: String) {
        instanceIdFlow.value = id
    }

    // What an instance without its own resolution gets
    val appResolution: StateFlow<GuestResolution> =
        prefs.guestResolution.stateIn(viewModelScope, SharingStarted.Eagerly, GuestResolution.BALANCED)

    fun setRefreshHz(hz: Int) = editInstance { it.copy(refreshHz = hz) }

    fun setResolution(resolution: GuestResolution?) = editInstance { it.copy(resolution = resolution?.name) }

    private fun editInstance(change: (VMInstance) -> VMInstance) {
        viewModelScope.launch {
            val current = instanceRepo.getById(instanceIdFlow.value) ?: return@launch
            instanceRepo.update(change(current))
        }
    }

    fun launch(instance: VMInstance) {
        viewModelScope.launch {
            instanceRepo.updateStatus(instance.id, VMStatus.BOOTING)
            instanceRepo.touchLastUsed(instance.id)
            vmManager.startInstance(instance)
        }
    }

    fun stop(instance: VMInstance) {
        viewModelScope.launch {
            vmManager.stopInstance(instance)
            instanceRepo.updateStatus(instance.id, VMStatus.STOPPED)
        }
    }

    fun delete(instance: VMInstance, onDeleted: () -> Unit) {
        viewModelScope.launch {
            try {
                vmManager.deleteInstanceFiles(instance)
                instanceRepo.delete(instance)
                onDeleted()
            } catch (e: Exception) {
                val message = e.message ?: "Could not delete instance"
                snapshotsFlow.update { it.copy(message = message) }
            }
        }
    }

    fun refreshDiagnostics() {
        val id = instanceIdFlow.value
        viewModelScope.launch { diagnosticsFlow.value = vmManager.fetchDiagnostics(id) }
    }

    private val snapshotsFlow = MutableStateFlow(SnapshotsUiState())
    val snapshots: StateFlow<SnapshotsUiState> = snapshotsFlow.asStateFlow()

    // Snapshot copies run in the background, this follows their results
    suspend fun observeSnapshotEvents() {
        vmManager.snapshotEvents.collect { event ->
            if (event.instanceId != instanceIdFlow.value) return@collect
            val what = if (event.kind == "restore") "Restore" else "Snapshot"
            val text = if (event.ok) "$what finished" else "$what failed: ${event.message}"
            snapshotsFlow.update { it.copy(busy = null, message = text) }
            loadSnapshots()
        }
    }

    fun loadSnapshots() {
        viewModelScope.launch {
            val instance = instanceRepo.getById(instanceIdFlow.value) ?: return@launch
            try {
                val items = vmManager.listSnapshots(instance)
                if (instance.id == instanceIdFlow.value) snapshotsFlow.update { it.copy(items = items) }
            } catch (e: IOException) {
                snapshotsFlow.update { it.copy(message = e.message) }
            }
        }
    }

    fun createSnapshot() {
        val name = "snapshot-" + SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ROOT).format(Date())
        runSnapshotJob("Creating a snapshot") { vmManager.createSnapshot(it, name) }
    }

    fun restoreSnapshot(name: String) = runSnapshotJob("Restoring $name") { vmManager.restoreSnapshot(it, name) }

    fun deleteSnapshot(name: String) {
        viewModelScope.launch {
            val instance = instanceRepo.getById(instanceIdFlow.value) ?: return@launch
            snapshotsFlow.update { it.copy(busy = "Deleting $name") }
            val reply = vmManager.deleteSnapshot(instance, name)
            snapshotsFlow.update { it.copy(busy = null, message = if (reply.ok) null else reply.payload) }
            loadSnapshots()
        }
    }

    fun clearSnapshotMessage() = snapshotsFlow.update { it.copy(message = null) }

    private fun runSnapshotJob(busyText: String, call: suspend (VMInstance) -> org.androidvirtualmachine.helper.HelperReply) {
        viewModelScope.launch {
            val instance = instanceRepo.getById(instanceIdFlow.value) ?: return@launch
            snapshotsFlow.update { it.copy(busy = busyText, message = null) }
            val reply = call(instance)
            if (!reply.ok) snapshotsFlow.update { it.copy(busy = null, message = reply.payload) }
        }
    }
}
