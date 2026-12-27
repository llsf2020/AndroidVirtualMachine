package org.androidvirtualmachine.domain

import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class InstanceProvisionerTest {
    @get:Rule val temp = TemporaryFolder()

    private fun rom(manifest: String): File = temp.newFile().also { file ->
        ZipOutputStream(file.outputStream()).use { zip ->
            for ((name, data) in listOf("vendor.img" to "vendor", "manifest.json" to manifest, "kernel" to "skip", "system.img" to "os")) {
                zip.putNextEntry(ZipEntry(name))
                zip.write(data.toByteArray())
                zip.closeEntry()
            }
        }
    }

    @Test
    fun preservesExistingInstance() = runBlocking {
        val dir = temp.newFolder()
        val data = File(dir, "data").apply { writeText("keep") }
        val result = InstanceProvisioner.provisionDirectory(dir) { error("must not write") }
        assertTrue(result.isFailure)
        assertEquals("keep", data.readText())
    }

    @Test
    fun streamsOnlyPayloadsInSlotOrder() = runBlocking {
        val files = linkedMapOf<String, ByteArrayOutputStream>()
        InstanceProvisioner.unpack(rom("{}"), Long.MAX_VALUE, {}) { names ->
            for (name in names) files[name] = ByteArrayOutputStream()
            files
        }
        assertEquals(listOf("manifest.json", "system.img", "vendor.img"), files.keys.toList())
        assertEquals(listOf("{}", "os", "vendor"), files.values.map { it.toString() })
    }

    @Test
    fun badChecksumRollsBackNewDirectory() = runBlocking {
        val dir = File(temp.root, "new")
        val vrom = rom("""{"sha256":{"system.img":"bad"}}""")
        val result = InstanceProvisioner.provisionDirectory(dir) {
            InstanceProvisioner.unpack(vrom, Long.MAX_VALUE, {}) { names ->
                names.associateWith { File(dir, it).outputStream() }
            }
        }
        assertTrue(result.exceptionOrNull() is IOException)
        assertTrue(!dir.exists())
    }
}
