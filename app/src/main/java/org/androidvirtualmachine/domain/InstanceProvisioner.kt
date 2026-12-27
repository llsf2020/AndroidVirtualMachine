package org.androidvirtualmachine.domain

import android.content.Context
import android.os.Binder
import android.os.ParcelFileDescriptor
import android.os.StatFs
import dagger.hilt.android.qualifiers.ApplicationContext
import java.io.File
import java.io.IOException
import java.io.OutputStream
import java.security.MessageDigest
import java.util.zip.ZipFile
import javax.inject.Inject
import javax.inject.Singleton
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.androidvirtualmachine.slot.ISlot

data class ProvisionProgress(val fraction: Float, val step: String)

data class VromManifest(val supportedAbis: List<String>, val sha256: Map<String, String>) {
    // True when the ROM only has 32-bit ARM userspace
    val isArm32Only: Boolean get() = supportedAbis.isNotEmpty() &&
        supportedAbis.none { it == "arm64-v8a" } &&
        supportedAbis.any { it.startsWith("armeabi") }

    companion object {
        fun parse(text: String): VromManifest = runCatching {
            val root = Json.parseToJsonElement(text).jsonObject
            VromManifest(
                supportedAbis = root["supportedAbis"]?.jsonArray?.map { it.jsonPrimitive.content }.orEmpty(),
                sha256 = root["sha256"]?.jsonObject?.mapValues { it.value.jsonPrimitive.content }.orEmpty(),
            )
        }.getOrDefault(VromManifest(emptyList(), emptyMap()))
    }
}

// Unpacks a .vrom into a new instance directory. The guest's own kernel entry is skipped, guests run on the phone's kernel.
@Singleton
class InstanceProvisioner @Inject constructor(@ApplicationContext private val context: Context) {
    val instancesDir: File = File(context.filesDir, "instances").also { it.mkdirs() }

    fun instanceDir(instanceId: String): File = File(instancesDir, instanceId)

    fun freeBytes(): Long = runCatching { StatFs(instancesDir.path).availableBytes }.getOrDefault(0L)

    suspend fun create(vrom: File, instanceId: String, onProgress: (ProvisionProgress) -> Unit): Result<File> =
        withContext(Dispatchers.IO) {
            val dir = instanceDir(instanceId)
            provisionDirectory(dir) {
                val files = mutableMapOf<String, OutputStream>()
                unpack(vrom, freeBytes(), onProgress) { names ->
                    try {
                        for (name in names) files[name] = File(dir, "$name.part").outputStream()
                        files
                    } catch (e: Exception) {
                        files.values.forEach { runCatching { it.close() } }
                        throw e
                    }
                }
                for (name in files.keys) {
                    if (!File(dir, "$name.part").renameTo(File(dir, name))) throw IOException("Could not finish writing $name")
                }
            }
        }

    // No multi-GB copies through Binder. The slot owns the staging directory and
    // only publishes it after the last digest has been checked and all files closed.
    suspend fun createInSlot(
        slot: ISlot,
        vrom: File,
        instanceId: String,
        onProgress: (ProvisionProgress) -> Unit,
        save: suspend () -> Unit,
    ): Result<Unit> = withContext(Dispatchers.IO) {
        val owner = Binder()
        var pending = false
        try {
            check(slot.protocolVersion() == ISlot.PROTOCOL_VERSION) { "Update the slot APK before importing" }
            unpack(vrom, freeBytes(), onProgress) { names ->
                require("ramdisk.img" !in names) { "Slots require a rootless ROM" }
                val pipes = slot.beginImport(instanceId, "vendor.img" in names, owner)
                pending = true
                if (pipes.size != names.size) {
                    pipes.forEach { it.close() }
                    error("Wrong number of slot files")
                }
                names.zip(pipes.map { ParcelFileDescriptor.AutoCloseOutputStream(it) }).toMap()
            }
            ensureActive()
            withContext(NonCancellable) {
                slot.finishImport(owner, true)
                pending = false
                try {
                    save()
                } catch (e: Exception) {
                    slot.wipe(instanceId)
                    throw e
                }
            }
            Result.success(Unit)
        } catch (e: Exception) {
            if (e is kotlinx.coroutines.CancellationException) throw e
            Result.failure(e)
        } finally {
            if (pending) runCatching { slot.finishImport(owner, false) }
        }
    }

    fun readManifest(instanceDir: File): VromManifest {
        val f = File(instanceDir, MANIFEST)
        return if (f.isFile) VromManifest.parse(f.readText()) else VromManifest(emptyList(), emptyMap())
    }

    companion object {
        const val MANIFEST = "manifest.json"
        private val PAYLOAD = listOf("system.img", "vendor.img", "ramdisk.img")
        private const val BUFFER = 256 * 1024
        private const val REPORT_STEP = 4L * 1024 * 1024
        private const val MB = 1024L * 1024L
        private const val SAFETY_BYTES = 256L * MB

        internal suspend fun provisionDirectory(dir: File, write: suspend () -> Unit): Result<File> {
            if (!dir.mkdir()) return Result.failure(IOException("Instance folder exists or cannot be created"))
            return try {
                write()
                Result.success(dir)
            } catch (e: Exception) {
                dir.deleteRecursively()
                if (e is kotlinx.coroutines.CancellationException) throw e
                Result.failure(e)
            }
        }

        internal suspend fun unpack(
            vrom: File,
            free: Long,
            onProgress: (ProvisionProgress) -> Unit,
            open: (List<String>) -> Map<String, OutputStream>,
        ) {
            ZipFile(vrom).use { zip ->
                val entry = zip.getEntry(MANIFEST) ?: throw IOException("This ROM file has no manifest.json")
                val text = zip.getInputStream(entry).bufferedReader().use { it.readText() }
                val manifest = VromManifest.parse(text)
                val wanted = PAYLOAD.mapNotNull { zip.getEntry(it) }
                if (wanted.none { it.name == "system.img" }) throw IOException("This ROM file has no system.img")
                val total = wanted.sumOf { it.size.coerceAtLeast(0L) }
                if (free < total + SAFETY_BYTES) {
                    throw IOException("Not enough free storage. The ROM needs ${total / MB} MB and only ${free / MB} MB are free.")
                }
                val outputs = open(listOf(MANIFEST) + wanted.map { it.name })
                try {
                    outputs.getValue(MANIFEST).write(text.toByteArray())
                    var done = 0L
                    var lastReport = 0L
                    val buf = ByteArray(BUFFER)
                    for (image in wanted) {
                        val name = image.name
                        val digest = MessageDigest.getInstance("SHA-256")
                        val out = outputs.getValue(name)
                        zip.getInputStream(image).use { input ->
                            while (true) {
                                currentCoroutineContext().ensureActive()
                                val n = input.read(buf)
                                if (n < 0) break
                                digest.update(buf, 0, n)
                                out.write(buf, 0, n)
                                done += n
                                if (done - lastReport >= REPORT_STEP || done == total) {
                                    lastReport = done
                                    onProgress(ProvisionProgress(if (total > 0) done.toFloat() / total else 1f, "Unpacking $name"))
                                }
                            }
                        }
                        val expected = manifest.sha256[name]
                        val actual = digest.digest().joinToString("") { "%02x".format(it) }
                        if (expected != null && !actual.equals(expected, ignoreCase = true)) {
                            throw IOException("$name is damaged (checksum mismatch). Download the ROM again.")
                        }
                    }
                    outputs.values.forEach { it.close() }
                } catch (e: Throwable) {
                    outputs.values.forEach { runCatching { it.close() } }
                    throw e
                }
            }
        }
    }
}
