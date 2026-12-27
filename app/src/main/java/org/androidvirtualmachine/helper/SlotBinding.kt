package org.androidvirtualmachine.helper

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.os.IBinder
import java.io.Closeable
import java.io.IOException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.androidvirtualmachine.BuildConfig
import org.androidvirtualmachine.data.models.SlotId
import org.androidvirtualmachine.slot.ISlot

class SlotBinding private constructor(private val context: Context, private val number: Int) :
    ServiceConnection,
    Closeable {
    private val ready = CompletableDeferred<ISlot>()
    val slot: ISlot get() = checkNotNull(remote) { "Slot $number disconnected" }

    @Volatile private var remote: ISlot? = null

    override fun onServiceConnected(name: ComponentName, service: IBinder) {
        val api = ISlot.Stub.asInterface(service)
        if (!ready.isCompleted) {
            remote = api
            ready.complete(api)
        }
    }

    override fun onServiceDisconnected(name: ComponentName) {
        remote = null
        ready.completeExceptionally(IOException("Slot $number disconnected"))
    }

    override fun onNullBinding(name: ComponentName) = onServiceDisconnected(name)

    override fun onBindingDied(name: ComponentName) = onServiceDisconnected(name)

    override fun close() {
        context.unbindService(this)
        remote = null
    }

    companion object {
        fun installed(context: Context, number: Int): Boolean {
            require(number in SlotId.numbers)
            val pkg = packageName(number)
            return context.packageManager.checkSignatures(context.packageName, pkg) == PackageManager.SIGNATURE_MATCH
        }

        private fun packageName(number: Int): String {
            val suffix = if (BuildConfig.DEBUG) ".debug" else ""
            return "org.androidvirtualmachine.slot$number$suffix"
        }

        suspend fun bind(context: Context, number: Int): SlotBinding {
            check(installed(context, number)) { "Install the matching signed Slot $number APK first" }
            val connection = SlotBinding(context.applicationContext, number)
            val intent = Intent().setClassName(packageName(number), "org.androidvirtualmachine.slot.SlotService")
            check(connection.context.bindService(intent, connection, Context.BIND_AUTO_CREATE)) { "Cannot bind Slot $number" }
            try {
                val api = withTimeoutOrNull(10_000) { connection.ready.await() } ?: error("Slot $number timed out")
                withContext(Dispatchers.IO) {
                    check(api.protocolVersion() == ISlot.PROTOCOL_VERSION && api.slotNumber() == number) {
                        "Update Slot $number to match AVM"
                    }
                }
                return connection
            } catch (e: Throwable) {
                connection.close()
                throw e
            }
        }
    }
}
