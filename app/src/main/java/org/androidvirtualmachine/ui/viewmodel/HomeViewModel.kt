package org.androidvirtualmachine.ui.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import javax.inject.Inject
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import org.androidvirtualmachine.data.models.VMInstance
import org.androidvirtualmachine.data.models.VMStatus
import org.androidvirtualmachine.data.repository.InstanceRepository
import org.androidvirtualmachine.domain.VineVMManager

data class HomeUiState(val instances: List<VMInstance> = emptyList(), val isLoading: Boolean = true, val error: String? = null)

@HiltViewModel
class HomeViewModel @Inject constructor(private val instanceRepo: InstanceRepository, private val vmManager: VineVMManager) : ViewModel() {

    private val errorFlow = MutableStateFlow<String?>(null)

    val uiState: StateFlow<HomeUiState> = instanceRepo.observeAll()
        .combine(errorFlow) { instances, error ->
            HomeUiState(instances = instances, isLoading = false, error = error)
        }
        .stateIn(
            scope = viewModelScope,
            // No grace period: sources are already-cached hot flows, so a rebuild on resubscribe is cheap
            started = SharingStarted.WhileSubscribed(),
            initialValue = HomeUiState(),
        )

    val hostSupports32bit: Boolean get() = vmManager.hostSupports32bit

    fun launchInstance(instance: VMInstance) {
        viewModelScope.launch {
            instanceRepo.updateStatus(instance.id, VMStatus.BOOTING)
            instanceRepo.touchLastUsed(instance.id)
            vmManager.startInstance(instance)
        }
    }

    fun stopInstance(instance: VMInstance) {
        viewModelScope.launch {
            vmManager.stopInstance(instance)
            instanceRepo.updateStatus(instance.id, VMStatus.STOPPED)
        }
    }

    fun deleteInstance(instance: VMInstance) {
        viewModelScope.launch {
            try {
                vmManager.deleteInstanceFiles(instance)
                instanceRepo.delete(instance)
            } catch (e: Exception) {
                val message = e.message ?: "Could not delete instance"
                errorFlow.value = message
            }
        }
    }

    fun clearError() {
        errorFlow.value = null
    }
}
