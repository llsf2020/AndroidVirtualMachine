package org.androidvirtualmachine.slot

import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Binder
import android.os.IBinder

/**
 * Hosts one isolated instance under this package's own uid (docs/avm/SLOTS.md).
 *
 * Step 1: the binder surface and its access control only. Engine start,
 * display and input arrive in later steps.
 */
class SlotService : Service() {
    private val binder = object : ISlot.Stub() {
        override fun protocolVersion(): Int {
            enforceCaller()
            return PROTOCOL_VERSION
        }

        override fun slotNumber(): Int {
            enforceCaller()
            return BuildConfig.SLOT_NUMBER
        }

        override fun helperCommand(line: String?): String {
            enforceCaller()
            return "ERR\tnot implemented"
        }
    }

    override fun onBind(intent: Intent?): IBinder = binder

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
        const val PROTOCOL_VERSION = 1

        /** The app that controls slots: debug slots pair with the debug app. */
        val CONTROLLER_PACKAGE: String =
            if (BuildConfig.DEBUG) "org.androidvirtualmachine.debug" else "org.androidvirtualmachine"
    }
}
