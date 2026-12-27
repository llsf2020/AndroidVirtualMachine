package org.androidvirtualmachine.data.models

import java.util.UUID

// The Room primary key carries the immutable assignment. Ordinary UUIDs keep
// their original meaning. Keep keys short for the guest's Unix socket paths.
object SlotId {
    val numbers = 1..4
    private val pattern = Regex("s([1-4])_[0-9a-f]{32}")

    fun create(number: Int): String {
        require(number in numbers)
        return "s${number}_" + UUID.randomUUID().toString().replace("-", "")
    }

    fun number(id: String): Int? = pattern.matchEntire(id)?.groupValues?.get(1)?.toInt()
}
