package org.androidvirtualmachine.helper

import android.os.ParcelFileDescriptor
import android.os.RemoteException
import java.io.InputStream
import java.io.OutputStream
import java.util.concurrent.TimeUnit
import org.androidvirtualmachine.slot.ISlot

/**
 * The engine running inside a slot APK (docs/avm/SLOTS.md), seen as a
 * [Process] so [HelperClient] speaks the helper protocol to it unchanged.
 *
 * [pipes] are the engine's stdin, stdout and stderr ends from
 * [ISlot.startEngine]; liveness, exit code and kill go over binder. A dead
 * slot (binder gone) counts as an exited engine.
 */
class SlotProcess(private val slot: ISlot, pipes: Array<ParcelFileDescriptor>) : Process() {
    init {
        require(pipes.size == 3) { "startEngine returned ${pipes.size} pipes, want 3" }
    }

    private val stdin = ParcelFileDescriptor.AutoCloseOutputStream(pipes[0])
    private val stdout = ParcelFileDescriptor.AutoCloseInputStream(pipes[1])
    private val stderr = ParcelFileDescriptor.AutoCloseInputStream(pipes[2])

    override fun getOutputStream(): OutputStream = stdin

    override fun getInputStream(): InputStream = stdout

    override fun getErrorStream(): InputStream = stderr

    override fun waitFor(): Int {
        while (!waitFor(WAIT_SLICE_MS, TimeUnit.MILLISECONDS)) {
            // keep waiting; each slice is one bounded binder call
        }
        return exitValue()
    }

    override fun waitFor(timeout: Long, unit: TimeUnit): Boolean = try {
        slot.waitEngine(unit.toMillis(timeout))
    } catch (_: RemoteException) {
        true
    }

    override fun exitValue(): Int {
        val code = try {
            slot.engineExitCode()
        } catch (_: RemoteException) {
            return SLOT_DIED
        }
        if (code == ISlot.ENGINE_RUNNING) throw IllegalThreadStateException("slot engine is running")
        return code
    }

    override fun isAlive(): Boolean = try {
        slot.engineExitCode() == ISlot.ENGINE_RUNNING
    } catch (_: RemoteException) {
        false
    }

    override fun destroy() {
        runCatching { slot.stopEngine() }
        runCatching { stdin.close() }
        runCatching { stdout.close() }
        runCatching { stderr.close() }
    }

    companion object {
        /** Exit code reported when the slot process itself is gone. */
        const val SLOT_DIED = 255
        private const val WAIT_SLICE_MS = 10_000L
    }
}
