package org.androidvirtualmachine.native

import android.view.Surface

// The part of the engine that lives in the app process: probing the device and drawing the guest's frames
object VineRuntime {
    val isLoaded: Boolean = try {
        System.loadLibrary("vine_runtime")
        true
    } catch (_: UnsatisfiedLinkError) {
        false
    }

    external fun getRuntimeVersion(): String

    external fun hostSupportsAArch32(): Boolean

    external fun probeHost(): String

    external fun verifyQemu(path: String): Boolean

    // Opens <instance>/shared/vinefb, returns 0 while the guest has not created it yet
    external fun openDisplay(vinefbPath: String): Long

    /** A vinefb fd passed over binder by a slot APK (docs/avm/SLOTS.md); the fd stays the caller's. */
    external fun openDisplayFd(fd: Int): Long

    /** Maps the slot's new vinefb fd after a guest restart. */
    external fun reopenDisplayFd(handle: Long, fd: Int): Boolean

    external fun closeDisplay(handle: Long)

    external fun attachSurface(handle: Long, surface: Surface?)

    external fun detachSurface(handle: Long)

    // The guest's frame rate for the phone's display to match
    external fun setDisplayFrameRate(handle: Long, refreshHz: Int)

    external fun startRendering(handle: Long): Boolean

    external fun stopRendering(handle: Long)

    // {open, rendering, width, height, guest frames, frames drawn}
    external fun displayInfo(handle: Long): LongArray
}
