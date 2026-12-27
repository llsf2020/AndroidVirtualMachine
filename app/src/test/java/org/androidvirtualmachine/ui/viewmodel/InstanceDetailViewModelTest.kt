package org.androidvirtualmachine.ui.viewmodel

import com.google.common.truth.Truth.assertThat
import io.mockk.coEvery
import io.mockk.coVerify
import io.mockk.coVerifyOrder
import io.mockk.every
import io.mockk.mockk
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.androidvirtualmachine.data.models.GuestResolution
import org.androidvirtualmachine.data.models.VMInstance
import org.androidvirtualmachine.data.models.VMStatus
import org.androidvirtualmachine.data.repository.AppPreferences
import org.androidvirtualmachine.data.repository.InstanceRepository
import org.androidvirtualmachine.domain.VineVMManager
import org.junit.After
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class InstanceDetailViewModelTest {
    private val testDispatcher = UnconfinedTestDispatcher()

    private lateinit var instanceRepo: InstanceRepository
    private lateinit var vmManager: VineVMManager
    private lateinit var viewModel: InstanceDetailViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(testDispatcher)
        instanceRepo = mockk(relaxed = true)
        vmManager = mockk(relaxed = true)
        every { instanceRepo.observeAll() } returns flowOf(listOf(buildInstance("id-1")))
        val prefs: AppPreferences = mockk(relaxed = true)
        every { prefs.guestResolution } returns flowOf(GuestResolution.BALANCED)
        viewModel = InstanceDetailViewModel(instanceRepo, vmManager, prefs)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    // uiState.first { predicate } suspends until the flow actually produces a matching value, instead of reading .value after a fixed advanceUntilIdle() and hoping enough dispatcher hops happened

    @Test
    fun `initial uiState has no instance until load is called`() = runTest(testDispatcher) {
        val state = viewModel.uiState.first()
        assertThat(state.instance).isNull()
    }

    @Test
    fun `load surfaces the matching instance from the repository`() = runTest(testDispatcher) {
        viewModel.load("id-1")
        val state = viewModel.uiState.first { it.instance != null }
        assertThat(state.instance?.id).isEqualTo("id-1")
    }

    @Test
    fun `load with an unknown id surfaces no instance`() = runTest(testDispatcher) {
        viewModel.load("does-not-exist")
        val state = viewModel.uiState.first()
        assertThat(state.instance).isNull()
    }

    @Test
    fun `launch updates status to BOOTING and starts the vm`() = runTest(testDispatcher) {
        val instance = buildInstance("launch-id")
        viewModel.launch(instance)
        coVerify { instanceRepo.updateStatus("launch-id", VMStatus.BOOTING) }
        coVerify { instanceRepo.touchLastUsed("launch-id") }
        coVerify { vmManager.startInstance(instance) }
    }

    @Test
    fun `stop calls vmManager and resets status to STOPPED`() = runTest(testDispatcher) {
        val instance = buildInstance("stop-id", status = VMStatus.RUNNING)
        viewModel.stop(instance)
        coVerify { vmManager.stopInstance(instance) }
        coVerify { instanceRepo.updateStatus("stop-id", VMStatus.STOPPED) }
    }

    @Test
    fun `delete on a stopped instance does not force-kill first`() = runTest(testDispatcher) {
        val instance = buildInstance("del-id", status = VMStatus.STOPPED)
        var deleted = false
        viewModel.delete(instance) { deleted = true }
        assertThat(deleted).isTrue()
        coVerify(exactly = 0) { vmManager.killInstance(any()) }
        coVerify { instanceRepo.delete(instance) }
    }

    @Test
    fun `running instance cleanup completes before row deletion`() = runTest(testDispatcher) {
        val instance = buildInstance("del-running-id", status = VMStatus.RUNNING)
        var deleted = false
        viewModel.delete(instance) { deleted = true }
        assertThat(deleted).isTrue()
        coVerifyOrder {
            vmManager.deleteInstanceFiles(instance)
            instanceRepo.delete(instance)
        }
    }

    @Test
    fun `failed cleanup keeps the detail screen open`() = runTest(testDispatcher) {
        val instance = buildInstance("unavailable")
        coEvery { vmManager.deleteInstanceFiles(instance) } throws IllegalStateException("Slot unavailable")
        var deleted = false
        viewModel.delete(instance) { deleted = true }
        assertThat(deleted).isFalse()
        assertThat(viewModel.snapshots.value.message).isEqualTo("Slot unavailable")
        coVerify(exactly = 0) { instanceRepo.delete(instance) }
    }

    @Test
    fun `refreshDiagnostics surfaces vmManager diagnostics text`() = runTest(testDispatcher) {
        viewModel.load("id-1")
        coEvery { vmManager.fetchDiagnostics("id-1") } returns "mount table: ok"
        viewModel.refreshDiagnostics()
        val state = viewModel.uiState.first { it.diagnostics.isNotBlank() }
        assertThat(state.diagnostics).isEqualTo("mount table: ok")
    }

    @Test
    fun `display settings are saved on the instance`() = runTest(testDispatcher) {
        val instance = buildInstance("id-1")
        coEvery { instanceRepo.getById("id-1") } returns instance
        viewModel.load("id-1")
        viewModel.setRefreshHz(120)
        coVerify { instanceRepo.update(instance.copy(refreshHz = 120)) }
        viewModel.setResolution(GuestResolution.LOW)
        coVerify { instanceRepo.update(instance.copy(resolution = "LOW")) }
    }

    private fun buildInstance(id: String, status: VMStatus = VMStatus.STOPPED) = VMInstance(
        id = id,
        name = "Instance $id",
        romId = "vine-rom-7",
        romVersion = "7.1.2",
        storagePath = "/data/instances/$id",
        status = status,
        androidVersionDisplay = "Android 7.1 Nougat",
    )
}
