package org.androidvirtualmachine.domain

import com.google.common.truth.Truth.assertThat
import java.util.UUID
import org.androidvirtualmachine.data.models.SlotId
import org.junit.Test

class SlotIdTest {
    @Test
    fun assignmentRoundTripsWithoutChangingLegacyIds() {
        assertThat(SlotId.number(UUID.randomUUID().toString())).isNull()
        for (number in 1..4) {
            val id = SlotId.create(number)
            assertThat(id).matches("s${number}_[a-f0-9]{32}")
            assertThat(SlotId.number(id)).isEqualTo(number)
            assertThat(SlotId.number("$id/other")).isNull()
        }
    }

    @Test
    fun rejectsUnknownSlots() {
        for (number in listOf(0, 5)) {
            assertThat(runCatching { SlotId.create(number) }.isFailure).isTrue()
        }
    }
}
