package org.androidvirtualmachine.domain

import android.content.Context
import android.content.Intent
import android.os.Build
import android.view.WindowManager
import androidx.core.content.ContextCompat
import dagger.hilt.android.qualifiers.ApplicationContext
import java.io.File
import java.io.IOException
import java.util.concurrent.ConcurrentHashMap
import javax.inject.Inject
import javax.inject.Singleton
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.androidvirtualmachine.BuildConfig
import org.androidvirtualmachine.data.models.AbiCompat
import org.androidvirtualmachine.data.models.GuestResolution
import org.androidvirtualmachine.data.models.ROMImage
import org.androidvirtualmachine.data.models.SlotId
import org.androidvirtualmachine.data.models.VMInstance
import org.androidvirtualmachine.data.models.VMStatus
import org.androidvirtualmachine.data.repository.AppPreferences
import org.androidvirtualmachine.data.repository.InstanceRepository
import org.androidvirtualmachine.domain.shortcuts.AppShortcutStore
import org.androidvirtualmachine.helper.GuestApp
import org.androidvirtualmachine.helper.GuestProtocol
import org.androidvirtualmachine.helper.HelperClient
import org.androidvirtualmachine.helper.HelperEvent
import org.androidvirtualmachine.helper.HelperLauncher
import org.androidvirtualmachine.helper.HelperProtocol
import org.androidvirtualmachine.helper.HelperReply
import org.androidvirtualmachine.helper.HelperState
import org.androidvirtualmachine.helper.SlotBinding
import org.androidvirtualmachine.helper.SlotProcess
import org.androidvirtualmachine.helper.SnapshotInfo
import org.androidvirtualmachine.helper.TouchPoint
import org.androidvirtualmachine.native.VineRuntime
import org.androidvirtualmachine.service.VineService

data class SnapshotEvent(val kind: String, val instanceId: String, val name: String, val ok: Boolean, val message: String)

@Singleton
class VineVMManager @Inject constructor(
    @ApplicationContext private val context: Context,
    private val instanceRepo: InstanceRepository,
    private val prefs: AppPreferences,
    private val provisioner: InstanceProvisioner,
    private val shortcutStore: AppShortcutStore,
) {
    private val scope = CoroutineScope(Dispatchers.IO + SupervisorJob())
    private val statusFlows = ConcurrentHashMap<String, MutableStateFlow<VMStatus>>()
    private val errorFlows = ConcurrentHashMap<String, MutableStateFlow<String?>>()
    private val pendingLaunch = ConcurrentHashMap<String, String>()
    private val startLocks = ConcurrentHashMap<String, Mutex>()
    private val persistQueue = Channel<Pair<String, VMStatus>>(Channel.UNLIMITED)
    private val snapshotEventFlow = MutableSharedFlow<SnapshotEvent>(extraBufferCapacity = 16)
    private var idleJob: Job? = null
    private var serviceCount = 0

    val hostAbis: List<String> = Build.SUPPORTED_ABIS.toList()
    val hostSupports32bit: Boolean by lazy { VineRuntime.isLoaded && VineRuntime.hostSupportsAArch32() }

    private val helper = HelperClient(scope) {
        val libDir = context.applicationInfo.nativeLibraryDir
        val qemu = File(libDir, HelperLauncher.QEMU_LIB).takeIf { it.isFile }?.path
        ProcessBuilder(HelperLauncher.command(libDir, provisioner.instancesDir.path, android.os.Process.myUid(), qemu)).start()
    }

    // Waydroid images under tawcroot, no root needed (docs/rootless.md)
    private val rootlessHelper = HelperClient(scope, requireRoot = false) {
        val debugSocket = if (BuildConfig.DEBUG) File(context.filesDir, "rootless.sock").path else null
        ProcessBuilder(HelperLauncher.rootlessCommand(context.applicationInfo.nativeLibraryDir, provisioner.instancesDir.path, debugSocket))
            .start()
    }

    val helperState: StateFlow<HelperState> = helper.state
    val snapshotEvents: SharedFlow<SnapshotEvent> = snapshotEventFlow.asSharedFlow()

    init {
        scope.launch { instanceRepo.resetAllStatuses() }
        scope.launch { for ((id, status) in persistQueue) runCatching { instanceRepo.updateStatus(id, status) } }
        scope.launch { helper.events.collect { onHelperEvent(it, rootless = false) } }
        scope.launch { rootlessHelper.events.collect { onHelperEvent(it, rootless = true) } }
    }

    // System-as-root images (Waydroid, no ramdisk) boot on the rootless engine, the others need root
    fun isRootless(instanceId: String): Boolean = !File(provisioner.instanceDir(instanceId), "ramdisk.img").exists()

    private class Session(val binding: SlotBinding, val client: HelperClient, val events: Job)

    private val slots = ConcurrentHashMap<String, Session>()
    private val disconnected = HelperClient(scope, requireRoot = false) { throw IOException("Slot not connected") }

    private fun helperFor(instanceId: String): HelperClient = when {
        SlotId.number(instanceId) != null -> slots[instanceId]?.client ?: disconnected
        isRootless(instanceId) -> rootlessHelper
        else -> helper
    }

    private suspend fun attachSlot(instance: VMInstance, number: Int) {
        val id = instance.id
        releaseSlot(id)
        val binding = SlotBinding.bind(context, number)
        try {
            val api = binding.slot
            check(api.instancePath(id) == instance.storagePath) { "Slot storage has changed" }
            val client = HelperClient(scope, requireRoot = false) {
                try {
                    SlotProcess(api, api.startEngine())
                } catch (e: Exception) {
                    throw IOException("Cannot start Slot $number", e)
                }
            }
            val events = scope.launch(start = CoroutineStart.UNDISPATCHED) {
                client.events.collect { event ->
                    if (slots[id]?.client === client) {
                        if (event.name == "helper_exit") {
                            fail(id, event.fields.firstOrNull() ?: "Slot $number disconnected")
                        } else if (event.fields.firstOrNull() == id) {
                            onHelperEvent(event, rootless = true, slotId = id)
                        }
                    }
                }
            }
            slots[id] = Session(binding, client, events)
        } catch (e: Throwable) {
            binding.close()
            throw e
        }
    }

    suspend fun forwardHardware(id: String) {
        val session = slots[id] ?: return
        SlotHardware(context, id, session.client).forward {
            slots[id] === session && flowFor(id).value == VMStatus.RUNNING
        }
    }

    private suspend fun releaseSlot(id: String) {
        val session = slots.remove(id) ?: return
        session.events.cancel()
        try {
            session.client.shutdown()
        } finally {
            session.binding.close()
        }
    }

    private suspend fun connectFor(instanceId: String): String? {
        val engine = helperFor(instanceId)
        if (SlotId.number(instanceId) != null) return if (engine.isReady) null else "Start the slot first"
        return (engine.connect() as? HelperState.Failed)?.reason
    }

    fun isRomCompatible(rom: ROMImage): Boolean = AbiCompat.romRunMode(rom, hostAbis) != AbiCompat.RunMode.UNAVAILABLE

    fun statusFlow(instanceId: String): StateFlow<VMStatus> = flowFor(instanceId).asStateFlow()

    // Why the last start failed, null while all is well
    fun errorFlow(instanceId: String): StateFlow<String?> = errorFlows.getOrPut(instanceId) { MutableStateFlow(null) }.asStateFlow()

    fun isActive(instanceId: String): Boolean = flowFor(instanceId).value in ACTIVE

    fun openDisplay(instance: VMInstance): Long {
        if (SlotId.number(instance.id) == null) {
            return VineRuntime.openDisplay(File(instance.storagePath, "shared/vinefb").path)
        }
        return runCatching {
            slots[instance.id]?.binding?.slot?.openDisplay(instance.id)?.use { VineRuntime.openDisplayFd(it.fd) }
        }.getOrNull() ?: 0L
    }

    // Tries to get root for the helper, which may show the superuser prompt. Returns the failure text or null on success.
    suspend fun checkRoot(): String? = (helper.connect() as? HelperState.Failed)?.reason

    fun startInstance(instance: VMInstance) {
        scope.launch { start(instance) }
    }

    private suspend fun start(instance: VMInstance) = startLocks.getOrPut(instance.id) { Mutex() }.withLock {
        if (isActive(instance.id)) return@withLock
        errorFlows[instance.id]?.value = null
        setStatus(instance.id, VMStatus.BOOTING)

        if (isRootless(instance.id) && hostAbis.none { it == "arm64-v8a" || it == "x86_64" }) {
            return@withLock fail(instance.id, "The rootless engine needs a 64-bit phone")
        }
        val number = SlotId.number(instance.id)
        if (number != null) {
            try {
                attachSlot(instance, number)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                return@withLock fail(instance.id, e.message ?: "Cannot open Slot $number")
            }
        }
        val engine = helperFor(instance.id)
        val up = engine.connect()
        if (up is HelperState.Failed) {
            releaseSlot(instance.id)
            return@withLock fail(instance.id, up.reason)
        }

        val needs32 = number == null && provisioner.readManifest(File(instance.storagePath)).isArm32Only && !hostSupports32bit
        val (screenW, screenH) = deviceScreenSize()
        val quality = instance.resolution?.let(GuestResolution::fromName) ?: prefs.guestResolution.first()
        val profile = if (number == null) DeviceProfile.ADAPTIVE else HardwareSettings.profile(context, instance.id)
        val plan = profile.display ?: DisplayPlanner.plan(screenW, screenH, prefs.screenFit.first(), quality)
        val reply = engine.request(
            "start",
            instance.id,
            instance.storagePath,
            "ram_mb=${instance.ramMb}",
            "cpu_cores=${instance.cpuCores}",
            "data_size_mb=${instance.storageMb}",
            "width=${plan.width}",
            "height=${plan.height}",
            "dpi=${plan.dpi}",
            "profile=${profile.name}",
            "refresh=${instance.refreshHz}",
            "network=${if (prefs.guestNetwork.first()) "nat" else "none"}",
            "graphics=${if (number == null && prefs.gpuAcceleration.first()) "gfxstream" else "cpu"}",
            "qemu32=${if (needs32) 1 else 0}",
            timeoutMs = 120_000,
        )
        if (!reply.ok) fail(instance.id, reply.payload.ifBlank { "The instance could not be started" })
    }

    fun stopInstance(instance: VMInstance) {
        scope.launch { halt(instance.id, force = false) }
    }

    fun killInstance(instanceId: String) {
        scope.launch { halt(instanceId, force = true) }
    }

    private suspend fun halt(instanceId: String, force: Boolean) {
        startLocks.getOrPut(instanceId) { Mutex() }.withLock { haltLocked(instanceId, force) }
    }

    private suspend fun haltLocked(instanceId: String, force: Boolean) {
        pendingLaunch.remove(instanceId)
        val engine = helperFor(instanceId)
        if (engine.isReady) engine.request(if (force) "kill" else "stop", instanceId, timeoutMs = 30_000)
        releaseSlot(instanceId)
        setStatus(instanceId, VMStatus.STOPPED)
    }

    // Stops the guest, then removes its files. Files made by the root helper need the helper to delete them.
    suspend fun deleteInstanceFiles(instance: VMInstance) = withContext(Dispatchers.IO) {
        startLocks.getOrPut(instance.id) { Mutex() }.withLock {
            haltLocked(instance.id, force = true)
            val number = SlotId.number(instance.id)
            if (number != null) {
                SlotBinding.bind(context, number).use { it.slot.wipe(instance.id) }
                HardwareSettings.clear(context, instance.id)
            } else {
                val dir = File(instance.storagePath)
                if (dir.exists()) dir.deleteRecursively()
                if (dir.exists() && connectFor(instance.id) == null) {
                    helperFor(instance.id).request("rmtree", dir.path, timeoutMs = 120_000)
                }
            }
            shortcutStore.forgetInstance(instance.id)
            statusFlows.remove(instance.id)
            errorFlows.remove(instance.id)
            Unit
        }
    }

    fun pauseInstance(instanceId: String) {
        scope.launch {
            val r = helperFor(instanceId).request("pause", instanceId)
            if (r.ok) setStatus(instanceId, VMStatus.PAUSED)
        }
    }

    fun resumeInstance(instanceId: String) {
        scope.launch {
            val r = helperFor(instanceId).request("resume", instanceId)
            if (r.ok) {
                setStatus(instanceId, VMStatus.RUNNING)
                drainLaunch(instanceId)
            }
        }
    }

    fun sendTouch(instanceId: String, action: Int, actionIndex: Int, points: List<TouchPoint>) {
        helperFor(instanceId).send(
            "agent_send",
            instanceId,
            GuestProtocol.touchLine(action, actionIndex, points),
            droppable = action == GuestProtocol.ACTION_MOVE,
        )
    }

    // Keys are fire and forget for the agent, so a ping decides between it and the guest's own `input` tool
    suspend fun pressKey(instanceId: String, keycode: Int) {
        val engine = helperFor(instanceId)
        if (engine.request("agent", instanceId, "1500", "ping").ok) {
            engine.send("agent_send", instanceId, GuestProtocol.keyLine(keycode, true))
            engine.send("agent_send", instanceId, GuestProtocol.keyLine(keycode, false))
            return
        }
        engine.request("exec", instanceId, "5000", "input", "keyevent", keycode.toString())
    }

    fun sendKey(instanceId: String, keycode: Int, down: Boolean) {
        helperFor(instanceId).send("agent_send", instanceId, GuestProtocol.keyLine(keycode, down))
    }

    fun sendText(instanceId: String, text: String) {
        helperFor(instanceId).send("agent_send", instanceId, GuestProtocol.textLine(text))
    }

    suspend fun listApps(instanceId: String): Result<List<GuestApp>> {
        val slot = SlotId.number(instanceId)
        if (slot != null && flowFor(instanceId).value != VMStatus.RUNNING) {
            return Result.failure(IOException("Start Slot $slot before refreshing apps"))
        }
        val failure = connectFor(instanceId)
        if (failure != null) return Result.failure(IOException(failure))
        val source = helperFor(instanceId)
        val reply = source.request("apps", instanceId, timeoutMs = 60_000)
        if (slot != null && (source !== helperFor(instanceId) || !source.isReady)) {
            return Result.failure(IOException("Slot $slot stopped during refresh"))
        }
        if (!reply.ok) return Result.failure(IOException(reply.payload))
        val apps = HelperProtocol.parseApps(reply.payload)
        shortcutStore.saveApps(instanceId, apps)
        return Result.success(apps)
    }

    suspend fun fetchIcon(instanceId: String, packageName: String): ByteArray? {
        val reply = helperFor(instanceId).request("icon", instanceId, packageName, timeoutMs = 20_000)
        if (!reply.ok) return null
        val png = HelperProtocol.decodeIcon(reply.payload) ?: return null
        shortcutStore.saveIcon(instanceId, packageName, png)
        return png
    }

    // Opens an app now when the instance is up, otherwise as soon as it has booted
    fun launchAppWhenReady(instanceId: String, packageName: String) {
        if (!HelperProtocol.isValidPackageName(packageName)) return
        // Queue first so a concurrent RUNNING event cannot lose the tap.
        pendingLaunch[instanceId] = packageName
        when (flowFor(instanceId).value) {
            VMStatus.RUNNING -> drainLaunch(instanceId)
            VMStatus.PAUSED -> resumeInstance(instanceId)
            else -> Unit
        }
    }

    private fun drainLaunch(instanceId: String) {
        val pkg = pendingLaunch.remove(instanceId) ?: return
        val engine = helperFor(instanceId)
        scope.launch {
            repeat(LAUNCH_ATTEMPTS) {
                if (engine !== helperFor(instanceId) || flowFor(instanceId).value != VMStatus.RUNNING) return@launch
                if (engine.request("launch", instanceId, pkg, timeoutMs = 20_000).ok) return@launch
                delay(LAUNCH_RETRY_MS)
            }
            if (engine === helperFor(instanceId) && isActive(instanceId)) {
                errorFlows.getOrPut(instanceId) { MutableStateFlow(null) }.value = "Could not open $pkg"
            }
        }
    }

    // A stopped slot has no active pipe. Bind its own helper temporarily, without
    // booting a guest, and serialize disk operations with start/stop/delete.
    private suspend fun slotStorage(instance: VMInstance, command: String, vararg args: String): HelperReply {
        return withContext(Dispatchers.IO) {
            val id = instance.id
            val number = requireNotNull(SlotId.number(id))
            startLocks.getOrPut(id) { Mutex() }.withLock {
                val live = isActive(id)
                if (live && command != "snapshots") return@withLock HelperReply(false, "Stop Slot $number first")
                try {
                    if (!live) attachSlot(instance, number)
                    val engine = helperFor(id)
                    if (!live) {
                        val state = engine.connect()
                        if (state is HelperState.Failed) return@withLock HelperReply(false, state.reason)
                    }
                    val reply = engine.request("slot_$command", id, *args, timeoutMs = 30 * 60_000L)
                    if (reply.ok && command == "restore") shortcutStore.clearCache(id)
                    reply
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    HelperReply(false, e.message ?: "Cannot access Slot $number")
                } finally {
                    if (!live) withContext(NonCancellable) { releaseSlot(id) }
                }
            }
        }
    }

    suspend fun listSnapshots(instance: VMInstance): List<SnapshotInfo> {
        if (SlotId.number(instance.id) != null) {
            val reply = slotStorage(instance, "snapshots")
            if (!reply.ok) throw IOException(reply.payload)
            return HelperProtocol.parseSnapshots(reply.payload)
        }
        val engine = helperFor(instance.id)
        if (engine.isReady) {
            val reply = engine.request("snapshots", instance.storagePath)
            if (reply.ok) return HelperProtocol.parseSnapshots(reply.payload)
        }
        val dir = File(instance.storagePath, "snapshots")
        val files = dir.listFiles { f -> f.isFile && f.name.endsWith(".img") }.orEmpty()
        return files.map { SnapshotInfo(it.name.removeSuffix(".img"), it.length(), it.length(), it.lastModified() / 1000) }
            .sortedByDescending { it.createdAtSec }
    }

    suspend fun createSnapshot(instance: VMInstance, name: String): HelperReply = snapshotCall("snapshot", instance, name)

    suspend fun restoreSnapshot(instance: VMInstance, name: String): HelperReply = snapshotCall("restore", instance, name)

    suspend fun deleteSnapshot(instance: VMInstance, name: String): HelperReply {
        if (SlotId.number(instance.id) != null) return slotStorage(instance, "delete_snapshot", name)
        val failure = connectFor(instance.id)
        if (failure != null) return HelperReply(false, failure)
        return helperFor(instance.id).request("delete_snapshot", instance.storagePath, name)
    }

    private suspend fun snapshotCall(command: String, instance: VMInstance, name: String): HelperReply {
        if (SlotId.number(instance.id) != null) {
            if (isActive(instance.id)) return HelperReply(false, "Stop the slot first")
            scope.launch {
                val result = slotStorage(instance, command, name)
                snapshotEventFlow.emit(SnapshotEvent(command, instance.id, name, result.ok, result.payload))
            }
            return HelperReply(true, "queued")
        }
        val failure = connectFor(instance.id)
        if (failure != null) return HelperReply(false, failure)
        return helperFor(instance.id).request(command, instance.id, instance.storagePath, name, timeoutMs = 30_000)
    }

    suspend fun fetchDiagnostics(instanceId: String): String {
        val lastError = errorFlows[instanceId]?.value
        val errorLine = if (lastError.isNullOrBlank()) "" else "Last error: $lastError\n\n"
        val engine = helperFor(instanceId)
        if (engine.isReady && isActive(instanceId)) {
            val reply = engine.request("diag", instanceId)
            if (reply.ok) return errorLine + reply.payload
        }
        return errorLine + deviceReport()
    }

    // What this phone offers the engine, plus the state of the root helper
    suspend fun deviceReport(): String {
        val sb = StringBuilder()
        sb.append("Host ABIs: ").append(hostAbis.joinToString(", ")).append('\n')
        if (VineRuntime.isLoaded) sb.append(VineRuntime.getRuntimeVersion()).append('\n').append(VineRuntime.probeHost()).append('\n')
        when (val s = helper.state.value) {
            is HelperState.Ready -> {
                sb.append("Root helper: running\n")
                val probe = helper.request("probe")
                if (probe.ok) sb.append(probe.payload)
            }
            is HelperState.Failed -> sb.append("Root helper: ").append(s.reason).append('\n')
            else -> sb.append("Root helper: not started yet. It starts with the first instance.\n")
        }
        when (val s = rootlessHelper.state.value) {
            is HelperState.Ready -> sb.append("Rootless engine: running\n")
            is HelperState.Failed -> sb.append("Rootless engine: ").append(s.reason).append('\n')
            else -> sb.append("Rootless engine: not started yet\n")
        }
        return sb.toString()
    }

    private fun onHelperEvent(event: HelperEvent, rootless: Boolean, slotId: String? = null) {
        if (!HelperProtocol.acceptsEvent(event, slotId)) return
        val f = event.fields
        when (event.name) {
            "state" -> {
                val id = f.getOrNull(0) ?: return
                val status = statusOf(f.getOrNull(1).orEmpty())
                if (status == VMStatus.ERROR) {
                    errorFlows.getOrPut(id) { MutableStateFlow(null) }.value =
                        f.getOrNull(2).orEmpty().ifBlank { "The instance stopped unexpectedly" }
                }
                setStatus(id, status)
                when (status) {
                    VMStatus.RUNNING -> drainLaunch(id)
                    VMStatus.STOPPED, VMStatus.ERROR -> pendingLaunch.remove(id)
                    else -> Unit
                }
            }
            "snapshot", "restore" -> {
                val e =
                    SnapshotEvent(
                        event.name,
                        f.getOrNull(0).orEmpty(),
                        f.getOrNull(1).orEmpty(),
                        f.getOrNull(2) == "ok",
                        f.getOrNull(3).orEmpty()
                    )
                snapshotEventFlow.tryEmit(e)
            }
            "helper_exit" -> {
                val reason = f.getOrNull(0).orEmpty()
                for ((id, flow) in statusFlows) {
                    if (flow.value in ACTIVE && SlotId.number(id) == null && isRootless(id) == rootless) {
                        errorFlows.getOrPut(id) { MutableStateFlow(null) }.value = reason
                        setStatus(id, VMStatus.ERROR)
                    }
                }
            }
        }
    }

    private fun statusOf(state: String): VMStatus = when (state) {
        "booting" -> VMStatus.BOOTING
        "running" -> VMStatus.RUNNING
        "paused" -> VMStatus.PAUSED
        "error" -> VMStatus.ERROR
        else -> VMStatus.STOPPED
    }

    private fun flowFor(instanceId: String): MutableStateFlow<VMStatus> = statusFlows.getOrPut(instanceId) {
        MutableStateFlow(VMStatus.STOPPED)
    }

    private fun fail(instanceId: String, reason: String) {
        pendingLaunch.remove(instanceId)
        errorFlows.getOrPut(instanceId) { MutableStateFlow(null) }.value = reason
        setStatus(instanceId, VMStatus.ERROR)
    }

    private fun setStatus(instanceId: String, status: VMStatus) {
        val flow = flowFor(instanceId)
        if (flow.value == status) return
        flow.value = status
        if (status !in ACTIVE && slots.containsKey(instanceId)) {
            scope.launch {
                startLocks.getOrPut(instanceId) { Mutex() }.withLock {
                    if (!isActive(instanceId)) releaseSlot(instanceId)
                }
            }
        }
        persistQueue.trySend(instanceId to status)
        refreshService()
    }

    private fun activeCount(): Int = statusFlows.values.count { it.value in ACTIVE }

    @Synchronized
    private fun refreshService() {
        val now = activeCount()
        if (now == serviceCount) return
        val before = serviceCount
        serviceCount = now
        when {
            now > 0 && before == 0 -> {
                idleJob?.cancel()
                idleJob = null
                val intent = Intent(context, VineService::class.java)
                    .setAction(VineService.ACTION_START)
                    .putExtra(VineService.EXTRA_RUNNING, now)
                runCatching { ContextCompat.startForegroundService(context, intent) }
            }
            now > 0 -> VineService.postCount(context, now)
            else -> {
                context.stopService(Intent(context, VineService::class.java))
                idleJob = scope.launch {
                    delay(IDLE_SHUTDOWN_MS)
                    if (activeCount() == 0) {
                        helper.shutdown()
                        rootlessHelper.shutdown()
                    }
                }
            }
        }
    }

    // Real size of the screen including the system bars, which is what the guest should fill
    private fun deviceScreenSize(): Pair<Int, Int> {
        val wm = context.getSystemService(Context.WINDOW_SERVICE) as WindowManager
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val b = wm.maximumWindowMetrics.bounds
            b.width() to b.height()
        } else {
            val m = android.util.DisplayMetrics()

            @Suppress("DEPRECATION")
            wm.defaultDisplay.getRealMetrics(m)
            m.widthPixels to m.heightPixels
        }
    }

    fun shutdown() {
        scope.launch {
            for (id in slots.keys.toList()) halt(id, force = false)
            helper.shutdown()
            rootlessHelper.shutdown()
        }
    }

    fun cleanup() {
        for (id in slots.keys.toList()) slots.remove(id)?.binding?.close()
        scope.cancel()
    }

    companion object {
        private val ACTIVE = setOf(VMStatus.BOOTING, VMStatus.RUNNING, VMStatus.PAUSED)
        private const val IDLE_SHUTDOWN_MS = 60_000L
        private const val LAUNCH_ATTEMPTS = 8
        private const val LAUNCH_RETRY_MS = 2_500L
    }
}
