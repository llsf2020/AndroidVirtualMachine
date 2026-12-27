package org.androidvirtualmachine.ui.viewmodel

import android.content.Context
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import dagger.hilt.android.qualifiers.ApplicationContext
import java.io.File
import java.util.UUID
import javax.inject.Inject
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.androidvirtualmachine.data.models.ROMImage
import org.androidvirtualmachine.data.models.SlotId
import org.androidvirtualmachine.data.models.VMInstance
import org.androidvirtualmachine.data.models.VMStatus
import org.androidvirtualmachine.data.repository.AppPreferences
import org.androidvirtualmachine.data.repository.InstanceRepository
import org.androidvirtualmachine.data.repository.ROMRepository
import org.androidvirtualmachine.domain.InstanceProvisioner
import org.androidvirtualmachine.domain.ProvisionProgress
import org.androidvirtualmachine.domain.StorageSizing
import org.androidvirtualmachine.helper.SlotBinding

sealed class CreateInstanceState {
    data object Idle : CreateInstanceState()

    data class Creating(val progress: Float = 0f, val step: String = "Preparing") : CreateInstanceState()

    data class Success(val instanceId: String) : CreateInstanceState()

    data class Error(val message: String) : CreateInstanceState()
}

@HiltViewModel
class CreateInstanceViewModel @Inject constructor(
    @ApplicationContext private val context: Context,
    private val instanceRepo: InstanceRepository,
    private val romRepo: ROMRepository,
    private val prefs: AppPreferences,
    private val provisioner: InstanceProvisioner,
) : ViewModel() {
    private val stateFlow = MutableStateFlow<CreateInstanceState>(CreateInstanceState.Idle)
    val state: StateFlow<CreateInstanceState> = stateFlow.asStateFlow()

    private val romFlow = MutableStateFlow<ROMImage?>(null)
    val rom: StateFlow<ROMImage?> = romFlow.asStateFlow()

    val instanceName = MutableStateFlow("")
    val selectedRamMb = MutableStateFlow(AppPreferences.DEFAULT_RAM_MB)
    val selectedStorageMb = MutableStateFlow(AppPreferences.DEFAULT_STORAGE_MB)
    val selectedCpuCores = MutableStateFlow(AppPreferences.DEFAULT_CPU_CORES)
    val selectedEmoji = MutableStateFlow("\uD83D\uDFE2")
    val installedSlots = SlotId.numbers.filter { SlotBinding.installed(context, it) }
    val selectedSlot = MutableStateFlow(0)
    val selectedRoot = MutableStateFlow(false)

    val allowRootInstances: StateFlow<Boolean> = prefs.allowRootInstances
        .stateIn(viewModelScope, SharingStarted.Eagerly, false)

    val isFormValid: StateFlow<Boolean> = instanceName
        .map { it.isNotBlank() }
        .stateIn(viewModelScope, SharingStarted.Eagerly, false)

    init {
        viewModelScope.launch {
            selectedRamMb.value = prefs.defaultRamMb.first()
            selectedStorageMb.value = prefs.defaultStorageMb.first()
            selectedCpuCores.value = prefs.defaultCpuCores.first()
        }
    }

    fun loadRom(romId: String) {
        romFlow.value = romRepo.getRom(romId)
        if (instanceName.value.isBlank()) {
            instanceName.value = romFlow.value?.displayName.orEmpty()
        }
    }

    fun createInstance() {
        val selectedRom = romFlow.value ?: return
        if (stateFlow.value is CreateInstanceState.Creating) return
        val romFile = selectedRom.localPath?.let { File(it) }?.takeIf { it.isFile }
        if (romFile == null) {
            stateFlow.value = CreateInstanceState.Error("This ROM is not downloaded yet. Download it from the ROMs tab first.")
            return
        }
        stateFlow.value = CreateInstanceState.Creating()

        val number = selectedSlot.value
        viewModelScope.launch {
            val instanceId = if (number == 0) UUID.randomUUID().toString() else SlotId.create(number)
            val storage = StorageSizing.clamp(selectedStorageMb.value, StorageSizing.maxMb(provisioner.freeBytes()))
            val progress: (ProvisionProgress) -> Unit = {
                stateFlow.value = CreateInstanceState.Creating(it.fraction, it.step)
            }
            suspend fun save(path: String) {
                val instance = VMInstance(
                    id = instanceId,
                    name = instanceName.value.trim(),
                    romId = selectedRom.id,
                    romVersion = selectedRom.androidVersion,
                    storagePath = path,
                    status = VMStatus.STOPPED,
                    ramMb = selectedRamMb.value,
                    cpuCores = selectedCpuCores.value,
                    storageMb = storage,
                    androidVersionDisplay = selectedRom.displayName,
                    isRooted = number == 0 && allowRootInstances.value && selectedRoot.value,
                    iconEmoji = selectedEmoji.value,
                )
                instanceRepo.save(instance)
            }
            try {
                if (number == 0) {
                    save(provisioner.create(romFile, instanceId, progress).getOrThrow().absolutePath)
                } else {
                    check(instanceRepo.observeAll().first().none { SlotId.number(it.id) == number }) { "Slot $number is occupied" }
                    SlotBinding.bind(context, number).use { binding ->
                        val api = binding.slot
                        val path = withContext(Dispatchers.IO) { api.instancePath(instanceId) }
                        provisioner.createInSlot(api, romFile, instanceId, progress) {
                            save(path)
                        }.getOrThrow()
                    }
                }
                stateFlow.value = CreateInstanceState.Success(instanceId)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                stateFlow.value = CreateInstanceState.Error(e.message ?: "Could not create the instance.")
            }
        }
    }

    fun resetState() {
        stateFlow.value = CreateInstanceState.Idle
    }
}
