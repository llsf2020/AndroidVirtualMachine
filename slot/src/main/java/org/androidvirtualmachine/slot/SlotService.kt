package org.androidvirtualmachine.slot

import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Binder
import android.os.IBinder
import android.os.ParcelFileDescriptor
import android.util.Log
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.SimpleFileVisitor
import java.nio.file.attribute.BasicFileAttributes
import java.util.concurrent.TimeUnit

/**
 * Hosts one isolated instance under this package's own uid (docs/avm/SLOTS.md).
 *
 * The engine is the same `libvine_helper.so --rootless` the app runs for
 * in-process instances; here it runs in the slot's process, on the slot's
 * private files dir, and AVM talks to it over pipes handed out by
 * [ISlot.startEngine].
 */
class SlotService : Service() {
    private val lock = Any()
    private var engine: Process? = null
    private var pending: Import? = null

    private inner class Import(val owner: IBinder, val target: File) : IBinder.DeathRecipient {
        override fun binderDied() {
            synchronized(lock) {
                if (pending === this) finishLocked(this, false)
            }
        }
    }

    private val staging: File get() = File(filesDir, "rom-import")

    private val instancesDir: File by lazy { File(filesDir, "instances").also { it.mkdirs() } }

    private val binder = object : ISlot.Stub() {
        override fun protocolVersion(): Int {
            enforceCaller()
            return PROTOCOL_VERSION
        }

        override fun slotNumber(): Int {
            enforceCaller()
            return BuildConfig.SLOT_NUMBER
        }

        override fun beginImport(instanceId: String?, vendor: Boolean, owner: IBinder): Array<ParcelFileDescriptor> {
            enforceCaller()
            val id = instanceId?.takeIf { INSTANCE_ID.matches(it) }
                ?: throw IllegalArgumentException("bad instance id")
            return synchronized(lock) {
                check(engine?.isAlive != true && pending == null) { "slot busy" }
                check(instancesDir.list()?.isEmpty() == true) { "slot occupied" }
                if (staging.exists()) check(staging.deleteRecursively()) { "cannot clear interrupted import" }
                check(staging.mkdir()) { "cannot stage ROM" }
                val request = Import(owner, File(instancesDir, id))
                val files = mutableListOf<ParcelFileDescriptor>()
                try {
                    owner.linkToDeath(request, 0)
                    pending = request
                    val names = mutableListOf("manifest.json", "system.img")
                    if (vendor) names.add("vendor.img")
                    for (name in names) {
                        val flags = ParcelFileDescriptor.MODE_CREATE or ParcelFileDescriptor.MODE_WRITE_ONLY
                        files.add(ParcelFileDescriptor.open(File(staging, name), flags))
                    }
                    files.toTypedArray()
                } catch (e: Exception) {
                    files.forEach { runCatching { it.close() } }
                    if (pending === request) finishLocked(request, false)
                    throw IllegalStateException("cannot open ROM staging files", e)
                }
            }
        }

        override fun finishImport(owner: IBinder, commit: Boolean) {
            enforceCaller()
            synchronized(lock) {
                val request = checkNotNull(pending) { "no import" }
                check(request.owner == owner) { "wrong import owner" }
                finishLocked(request, commit)
            }
        }

        override fun instancePath(instanceId: String): String {
            enforceCaller()
            require(INSTANCE_ID.matches(instanceId))
            return File(instancesDir, instanceId).path
        }

        override fun wipe(instanceId: String) {
            val target = File(instancePath(instanceId))
            synchronized(lock) {
                check(pending == null && engine?.isAlive != true) { "Stop the slot before deleting it" }
                if (!target.exists()) return
                // Guest rootfs trees contain symlinks. Never follow them during deletion.
                try {
                    val visitor = object : SimpleFileVisitor<Path>() {
                        override fun visitFile(file: Path, attrs: BasicFileAttributes): java.nio.file.FileVisitResult {
                            Files.delete(file)
                            return java.nio.file.FileVisitResult.CONTINUE
                        }

                        override fun postVisitDirectory(dir: Path, exc: IOException?): java.nio.file.FileVisitResult {
                            if (exc != null) throw exc
                            Files.delete(dir)
                            return java.nio.file.FileVisitResult.CONTINUE
                        }
                    }
                    Files.walkFileTree(target.toPath(), visitor)
                } catch (e: IOException) {
                    throw IllegalStateException("Could not delete the slot files", e)
                }
            }
        }

        override fun startEngine(): Array<ParcelFileDescriptor> {
            enforceCaller()
            return synchronized(lock) { startEngineLocked() }
        }

        override fun engineExitCode(): Int {
            enforceCaller()
            val proc = synchronized(lock) { engine } ?: return NEVER_STARTED
            return if (proc.isAlive) ISlot.ENGINE_RUNNING else proc.exitValue()
        }

        override fun waitEngine(timeoutMs: Long): Boolean {
            enforceCaller()
            val proc = synchronized(lock) { engine } ?: return true
            return proc.waitFor(timeoutMs.coerceIn(0, MAX_WAIT_MS), TimeUnit.MILLISECONDS)
        }

        override fun stopEngine() {
            enforceCaller()
            synchronized(lock) { engine }?.destroy()
        }

        override fun openDisplay(instanceId: String?): ParcelFileDescriptor? {
            enforceCaller()
            val id = instanceId?.takeIf { INSTANCE_ID.matches(it) }
                ?: throw IllegalArgumentException("bad instance id")
            val fb = File(instancesDir, "$id/shared/vinefb")
            if (!fb.isFile) return null
            return ParcelFileDescriptor.open(fb, ParcelFileDescriptor.MODE_READ_WRITE)
        }
    }

    override fun onBind(intent: Intent?): IBinder = binder

    override fun onDestroy() {
        synchronized(lock) {
            pending?.let { finishLocked(it, false) }
            engine?.destroy()
        }
        super.onDestroy()
    }

    private fun finishLocked(request: Import, commit: Boolean) {
        pending = null
        request.owner.unlinkToDeath(request, 0)
        if (!commit) {
            staging.deleteRecursively()
            return
        }
        check(!request.target.exists() && staging.renameTo(request.target)) { "cannot publish ROM" }
    }

    private fun startEngineLocked(): Array<ParcelFileDescriptor> {
        check(pending == null) { "ROM import in progress" }
        check(engine?.isAlive != true) { "engine already running" }
        val helper = File(applicationInfo.nativeLibraryDir, HELPER_LIB)
        check(helper.isFile) { "$HELPER_LIB is not packaged in this slot" }
        val proc = ProcessBuilder(helper.path, "--rootless", "--base", instancesDir.path).start()

        // createPipe() = [read end, write end]
        val stdin = ParcelFileDescriptor.createPipe()
        val stdout = ParcelFileDescriptor.createPipe()
        val stderr = ParcelFileDescriptor.createPipe()
        pump("stdin", ParcelFileDescriptor.AutoCloseInputStream(stdin[0]), proc.outputStream)
        pump("stdout", proc.inputStream, ParcelFileDescriptor.AutoCloseOutputStream(stdout[1]))
        pump("stderr", proc.errorStream, ParcelFileDescriptor.AutoCloseOutputStream(stderr[1]))
        engine = proc
        // AVM's ends. The generated stub writes them with
        // PARCELABLE_WRITE_RETURN_VALUE, which closes our copies after sending.
        return arrayOf(stdin[1], stdout[0], stderr[0])
    }

    /** Copies until EOF on either side, then closes both. Line protocol: flush every read. */
    private fun pump(name: String, from: InputStream, to: OutputStream) {
        Thread({
            try {
                from.use { input ->
                    to.use { output ->
                        val buf = ByteArray(PUMP_BUFFER)
                        while (true) {
                            val n = input.read(buf)
                            if (n < 0) break
                            output.write(buf, 0, n)
                            output.flush()
                        }
                    }
                }
            } catch (e: java.io.IOException) {
                Log.d(TAG, "pump $name ended: ${e.message}")
            }
        }, "slot-pump-$name").apply { isDaemon = true }.start()
    }

    /** Defence in depth next to the signature permission: only AVM itself may call. */
    private fun enforceCaller() {
        val caller = Binder.getCallingUid()
        val controller = try {
            packageManager.getPackageUid(CONTROLLER_PACKAGE, 0)
        } catch (_: PackageManager.NameNotFoundException) {
            throw SecurityException("AVM ($CONTROLLER_PACKAGE) is not installed")
        }
        if (caller != controller) throw SecurityException("uid $caller may not control this slot")
    }

    companion object {
        const val PROTOCOL_VERSION = 3
        private const val TAG = "AvmSlot"
        private const val HELPER_LIB = "libvine_helper.so"
        private const val NEVER_STARTED = -1
        private const val MAX_WAIT_MS = 30_000L
        private const val PUMP_BUFFER = 64 * 1024

        /** Same shape the app gives instance ids; nothing that can climb out of instances/. */
        private val INSTANCE_ID = Regex("s${BuildConfig.SLOT_NUMBER}_[0-9a-f]{32}")

        /** The app that controls slots: debug slots pair with the debug app. */
        val CONTROLLER_PACKAGE: String =
            if (BuildConfig.DEBUG) "org.androidvirtualmachine.debug" else "org.androidvirtualmachine"
    }
}
