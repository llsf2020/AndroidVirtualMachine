package org.androidvirtualmachine.data.repository

import kotlinx.serialization.Serializable
import org.androidvirtualmachine.data.models.ROMImage

@Serializable
data class ROMManifest(val version: Int = 1, val roms: List<ROMImage>)
