package org.androidvirtualmachine.domain

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.BatteryManager
import android.os.Bundle
import android.os.Looper
import android.os.SystemClock
import android.os.VibrationEffect
import android.os.Vibrator
import androidx.core.content.ContextCompat
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.androidvirtualmachine.helper.HelperClient
import org.androidvirtualmachine.helper.HelperProtocol

enum class HardwareSource { SENSORS, LOCATION, BATTERY, VIBRATION }

enum class HardwareMode { OFF, SIMULATED, HOST }

object HardwareSettings {
    private fun prefs(context: Context) = context.getSharedPreferences("slot_hardware", Context.MODE_PRIVATE)

    fun read(context: Context, id: String, source: HardwareSource): HardwareMode {
        val value = prefs(context).getString("$id.$source", null)
        return HardwareMode.entries.firstOrNull { it.name == value } ?: HardwareMode.OFF
    }

    fun write(context: Context, id: String, source: HardwareSource, mode: HardwareMode) {
        prefs(context).edit().putString("$id.$source", mode.name).apply()
    }

    fun profile(context: Context, id: String): DeviceProfile = DeviceProfile.fromName(prefs(context).getString("$id.profile", null))

    fun setProfile(context: Context, id: String, profile: DeviceProfile) {
        prefs(context).edit().putString("$id.profile", profile.name).apply()
    }

    fun clear(context: Context, id: String) {
        val editor = prefs(context).edit().remove("$id.profile")
        HardwareSource.entries.forEach { editor.remove("$id.$it") }
        editor.apply()
    }

    fun canLocate(context: Context) =
        context.checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED
}

// One resumed display and its original helper pipe. All callbacks run on main.
internal class SlotHardware(private val context: Context, private val id: String, private val client: HelperClient) {
    private val modes = HardwareSource.entries.associateWith { HardwareSettings.read(context, id, it) }
    private val sensors = mapOf(
        Sensor.TYPE_ACCELEROMETER to "accel",
        Sensor.TYPE_GYROSCOPE to "gyro",
        Sensor.TYPE_MAGNETIC_FIELD to "mag",
        Sensor.TYPE_LIGHT to "light",
        Sensor.TYPE_PROXIMITY to "proximity",
    )
    private val cleanup = mutableListOf<() -> Unit>()
    private var open = false

    suspend fun forward(current: () -> Boolean) {
        if (!current() || modes.values.all { it == HardwareMode.OFF }) return
        val vibrate = modes[HardwareSource.VIBRATION] == HardwareMode.HOST
        try {
            val command = if (vibrate) "open-vibration" else "open"
            if (!client.request("hardware", id, command).ok || !current()) return
            open = true
            fun send(record: String) {
                if (open && current()) client.send("hardware", id, record, droppable = true)
            }

            if (modes[HardwareSource.SENSORS] == HardwareMode.HOST) listenSensors(::send)
            if (modes[HardwareSource.LOCATION] == HardwareMode.HOST) listenLocation(::send)
            if (modes[HardwareSource.BATTERY] == HardwareMode.HOST) listenBattery(::send)
            coroutineScope {
                if (vibrate) launch { listenVibration(current) }
                if (HardwareMode.SIMULATED in modes.values) {
                    launch {
                        while (current()) {
                            simulate(::send)
                            delay(if (modes[HardwareSource.SENSORS] == HardwareMode.SIMULATED) 100L else 1000L)
                        }
                    }
                }
                awaitCancellation()
            }
        } finally {
            open = false
            client.send("hardware", id, "close")
            cleanup.forEach { runCatching(it) }
        }
    }

    private fun simulate(send: (String) -> Unit) {
        val now = SystemClock.elapsedRealtimeNanos()
        if (modes[HardwareSource.SENSORS] == HardwareMode.SIMULATED) {
            send("accel $now 0 0 9.80665")
            send("gyro $now 0 0 0")
            send("mag $now 0 25 -40")
            send("light $now 300")
            send("proximity $now 5")
        }
        if (modes[HardwareSource.LOCATION] == HardwareMode.SIMULATED) send("location $now 0 0 10")
        if (modes[HardwareSource.BATTERY] == HardwareMode.SIMULATED) send("battery $now 80 0")
    }

    private fun listenSensors(send: (String) -> Unit) {
        val manager = context.getSystemService(SensorManager::class.java) ?: return
        val listener = object : SensorEventListener {
            override fun onAccuracyChanged(sensor: Sensor, accuracy: Int) = Unit

            override fun onSensorChanged(event: SensorEvent) {
                val kind = sensors[event.sensor.type] ?: return
                val count = if (kind == "light" || kind == "proximity") 1 else 3
                val values = event.values.take(count)
                if (values.size == count && values.all { it.isFinite() }) {
                    send("$kind ${event.timestamp} ${values.joinToString(" ")}")
                }
            }
        }
        cleanup.add { manager.unregisterListener(listener) }
        for (type in sensors.keys) {
            val sensor = manager.getDefaultSensor(type) ?: continue
            runCatching { manager.registerListener(listener, sensor, 100_000) }
        }
    }

    @Suppress("OVERRIDE_DEPRECATION")
    private fun listenLocation(send: (String) -> Unit) {
        if (!HardwareSettings.canLocate(context)) return
        val manager = context.getSystemService(LocationManager::class.java) ?: return
        val listener = object : LocationListener {
            override fun onLocationChanged(location: Location) {
                if (!HardwareSettings.canLocate(context)) return
                send("location ${location.elapsedRealtimeNanos} ${location.latitude} ${location.longitude} ${location.accuracy}")
            }

            override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) = Unit
            override fun onProviderEnabled(provider: String) = Unit
            override fun onProviderDisabled(provider: String) = Unit
        }
        cleanup.add { manager.removeUpdates(listener) }
        val fine = context.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
        val provider = if (fine && LocationManager.GPS_PROVIDER in manager.allProviders) {
            LocationManager.GPS_PROVIDER
        } else {
            LocationManager.NETWORK_PROVIDER
        }
        runCatching { manager.requestLocationUpdates(provider, 1000L, 0f, listener, Looper.getMainLooper()) }
    }

    private fun listenBattery(send: (String) -> Unit) {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) {
                val level = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
                val scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, 0)
                val plugged = if (intent.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) == 0) 0 else 1
                if (scale > 0 && level in 0..scale) send("battery ${SystemClock.elapsedRealtimeNanos()} ${100L * level / scale} $plugged")
            }
        }
        val filter = IntentFilter(Intent.ACTION_BATTERY_CHANGED)
        ContextCompat.registerReceiver(context, receiver, filter, ContextCompat.RECEIVER_NOT_EXPORTED)
        cleanup.add { context.unregisterReceiver(receiver) }
    }

    @Suppress("DEPRECATION")
    private suspend fun listenVibration(current: () -> Boolean) {
        val vibrator = context.getSystemService(Vibrator::class.java) ?: return
        var next = 0L
        client.events.collect { event ->
            val ms = HelperProtocol.vibrationMillis(event, id) ?: return@collect
            val now = SystemClock.elapsedRealtime()
            if (current() && now >= next) {
                next = now + 1000L
                runCatching { vibrator.vibrate(VibrationEffect.createOneShot(ms, VibrationEffect.DEFAULT_AMPLITUDE)) }
            }
        }
    }
}
