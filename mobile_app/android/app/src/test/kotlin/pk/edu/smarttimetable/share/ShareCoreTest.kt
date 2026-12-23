package pk.edu.smarttimetable.share

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.awt.image.BufferedImage
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.InputStream
import java.nio.file.Files
import java.nio.file.attribute.PosixFilePermission
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import javax.imageio.ImageIO

/** Real file bytes for each format (JVM encoders; PDF/XLS/XLSX built to their published structure). */
object Samples {
    fun image(format: String, seed: Int = 0): ByteArray {
        val img = BufferedImage(320, 240, BufferedImage.TYPE_INT_RGB)
        for (x in 0 until 320) for (y in 0 until 240) img.setRGB(x, y, if ((x + y + seed) % 37 == 0) 0 else 0xFFFFFF)
        return ByteArrayOutputStream().also { ImageIO.write(img, format, it) }.toByteArray()
    }

    val pdf: ByteArray = """%PDF-1.4
1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj
2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj
3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj
trailer << /Root 1 0 R >>
%%EOF
""".toByteArray()

    fun xlsx(): ByteArray = ByteArrayOutputStream().also { bos ->
        ZipOutputStream(bos).use { z ->
            for ((n, c) in listOf("[Content_Types].xml" to "<Types/>", "xl/workbook.xml" to "<workbook/>")) {
                z.putNextEntry(ZipEntry(n)); z.write(c.toByteArray()); z.closeEntry()
            }
        }
    }.toByteArray()

    val xls: ByteArray = byteArrayOf(0xD0.toByte(), 0xCF.toByte(), 0x11, 0xE0.toByte(), 0xA1.toByte(), 0xB1.toByte(),
        0x1A, 0xE1.toByte()) + ByteArray(2048)
    val csv = "Day,Time,Course\r\nMonday,08:00-09:30,Programming Fundamentals\r\n".toByteArray()
    val exe = byteArrayOf(0x4D, 0x5A, 0x90.toByte(), 0) + ByteArray(4096)
}

/** Stands in for ContentResolver in JVM tests: serves bytes and records whether the stream was opened. */
class TestSource(
    private val bytes: ByteArray,
    private val name: String?,
    override val declaredMime: String?,
    private val size: Long? = bytes.size.toLong(),
    override val scheme: String? = "content",
    override val authority: String? = "com.whatsapp.provider.media",
    private val failOpen: Exception? = null,
) : ContentSource {
    var opened = false
    override fun displayName() = name
    override fun declaredSize() = size
    override fun open(): InputStream {
        opened = true
        failOpen?.let { throw it }
        return ByteArrayInputStream(bytes)
    }
}

/** Never-ending stream (a provider that hides or lies about the size). */
class EndlessSource(override val declaredMime: String?, private val size: Long?) : ContentSource {
    override val scheme = "content"
    override val authority = "com.google.android.apps.docs.storage"
    var served = 0L
    override fun displayName() = "huge.pdf"
    override fun declaredSize() = size
    override fun open(): InputStream = object : InputStream() {
        private val pdfHead = "%PDF-1.7\n".toByteArray()
        override fun read(): Int = throw UnsupportedOperationException()
        override fun read(b: ByteArray, off: Int, len: Int): Int {
            val n = len
            for (i in 0 until n) b[off + i] = if (served + i < pdfHead.size) pdfHead[(served + i).toInt()] else 0x30
            served += n
            return n
        }
    }
}

class ShareRulesTest {
    @Test fun everySupportedFormatIsRecognisedFromContent() {
        val cases = listOf(
            Triple(Samples.pdf, "CUI_Timetable.pdf", ShareRules.Kind.PDF),
            Triple(Samples.xlsx(), "timetable.xlsx", ShareRules.Kind.XLSX),
            Triple(Samples.xls, "timetable.xls", ShareRules.Kind.XLS),
            Triple(Samples.csv, "timetable.csv", ShareRules.Kind.CSV),
            Triple(Samples.image("jpg"), "IMG-WA0001.jpg", ShareRules.Kind.JPEG),
            Triple(Samples.image("jpg"), "scan.jpeg", ShareRules.Kind.JPEG),
            Triple(Samples.image("png"), "Screenshot.png", ShareRules.Kind.PNG),
        )
        for ((bytes, name, kind) in cases) {
            assertEquals(name, kind, ShareRules.decide(name, kind.mime, bytes).getOrThrow())
            assertEquals("$name, generic MIME", kind, ShareRules.decide(name, "application/octet-stream", bytes).getOrThrow())
        }
    }

    @Test fun nameWithoutExtensionIsDecidedByContent() {
        assertEquals(ShareRules.Kind.JPEG, ShareRules.decide("IMG-20261212-WA0001", "image/jpeg", Samples.image("jpg")).getOrThrow())
        assertEquals(ShareRules.Kind.PDF, ShareRules.decide("document", null, Samples.pdf).getOrThrow())
    }

    @Test fun csvEncodings() {
        val text = String(Samples.csv)
        for (cs in listOf(Charsets.UTF_8, Charsets.UTF_16, Charsets.ISO_8859_1)) {
            assertEquals(cs.name(), ShareRules.Kind.CSV, ShareRules.decide("t.csv", "text/csv", text.toByteArray(cs)).getOrThrow())
        }
    }

    @Test fun disguisedAndUnsupportedFilesAreRejected() {
        fun code(bytes: ByteArray, name: String, mime: String?) =
            (ShareRules.decide(name, mime, bytes).exceptionOrNull() as ShareRejection).code
        assertEquals("content_mismatch", code(Samples.exe, "timetable.pdf", "application/pdf"))
        assertEquals("content_mismatch", code(Samples.image("png"), "timetable.pdf", null))
        assertEquals("content_mismatch", code(Samples.pdf, "timetable.pdf", "image/png"))
        assertEquals("unsupported_file_type", code(Samples.exe, "setup", null))
        assertEquals("content_mismatch", code(ByteArray(256) { it.toByte() }, "data.csv", "text/csv"))
        // xls <-> xlsx export mix-ups are accepted as what the content really is
        assertEquals(ShareRules.Kind.XLS, ShareRules.decide("t.xlsx", null, Samples.xls).getOrThrow())
    }

    @Test fun precheckBeforeCopying() {
        assertNull(ShareRules.precheck("t.pdf", "application/pdf", 1000))
        assertNull(ShareRules.precheck("t", null, null))
        // a dot inside a title is not an extension
        assertNull(ShareRules.precheck("Timetable V-4. Fall 2026", "application/pdf", 1000))
        assertNull(ShareRules.precheck("BCS timetable v1.2", "application/pdf", 1000))
        assertEquals("unsupported_file_type", ShareRules.precheck("song.mp3", "audio/mpeg", 10)!!.code)
        assertEquals("unsupported_file_type", ShareRules.precheck("t.pdf", "video/mp4", 10)!!.code)
        assertEquals("unsupported_file_type", ShareRules.precheck("notes.txt", "text/plain", 10)!!.code)
        assertEquals("file_too_large", ShareRules.precheck("t.pdf", "application/pdf", ShareRules.MAX_BYTES + 1)!!.code)
        assertNull(ShareRules.precheck("t.pdf", "application/pdf", ShareRules.MAX_BYTES))
        assertEquals("empty_file", ShareRules.precheck("t.pdf", "application/pdf", 0)!!.code)
    }

    @Test fun displayNamesAreSanitised() {
        assertEquals("passwd.pdf", ShareRules.sanitizeDisplayName("../../etc/passwd.pdf"))
        assertEquals("tt.xlsx", ShareRules.sanitizeDisplayName("C:\\Users\\a\\tt.xlsx"))
        assertEquals("Timetable.pdf", ShareRules.sanitizeDisplayName("  Time\u200btable\u202e.pdf "))
        assertEquals("shared-file.pdf", ShareRules.sanitizeDisplayName("", ShareRules.Kind.PDF))
        assertEquals("IMG-WA0001.jpg", ShareRules.sanitizeDisplayName("IMG-WA0001", ShareRules.Kind.JPEG))
        assertEquals("Caf\u00e9.pdf", ShareRules.sanitizeDisplayName("Cafe\u0301.pdf"))
        val long = ShareRules.sanitizeDisplayName("a".repeat(400) + ".xlsx")
        assertEquals(150, long.length); assertTrue(long.endsWith(".xlsx"))
    }

    @Test fun onlyContentUrisFromOtherAppsAreAccepted() {
        val own = "pk.edu.smarttimetable"
        assertNull(UriSafety.check("content", "com.whatsapp.provider.media", own))
        assertNull(UriSafety.check("content", "com.android.providers.downloads.documents", own))
        assertNull(UriSafety.check("content", "com.google.android.apps.docs.storage", own))
        assertNull(UriSafety.check("content", "media", own))
        assertEquals("unsafe_source", UriSafety.check("file", null, own)!!.code)
        assertEquals("unsafe_source", UriSafety.check("http", "evil.example", own)!!.code)
        assertEquals("unsafe_source", UriSafety.check(null, null, own)!!.code)
        assertEquals("unsafe_source", UriSafety.check("content", "pk.edu.smarttimetable.fileprovider", own)!!.code)
        assertEquals("unsafe_source", UriSafety.check("CONTENT", "PK.EDU.SMARTTIMETABLE", own)!!.code)
    }
}

class ShareImporterTest {
    @get:Rule val tmp = TemporaryFolder()
    private var clock = 1_800_000_000_000L
    private fun store(dir: File = tmp.root.resolve("shared_incoming")) = PendingShareStore(dir) { clock }
    private fun importer(s: PendingShareStore = store(), max: Long = ShareRules.MAX_BYTES) =
        ShareImporter("pk.edu.smarttimetable", s, max, now = { clock })
    private fun sha(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }
    private fun filesIn(s: PendingShareStore) = s.dir.listFiles().orEmpty().map { it.name }.sorted()

    @Test fun copiesPrivatelyWithHashAndMetadata() {
        val s = store()
        val png = Samples.image("png")
        val r = importer(s).importBatch(listOf(TestSource(png, "Screenshot.png", "image/png")), Origin.SHARE, "com.whatsapp")
        assertTrue(r.rejected.isEmpty())
        val rec = r.accepted.single()
        assertEquals(ShareRules.Kind.PNG, rec.kind)
        assertEquals(sha(png), rec.sha256)
        assertEquals(png.size.toLong(), rec.sizeBytes)
        assertEquals("com.whatsapp", rec.sourceApp)
        val f = File(rec.path)
        assertEquals(s.dir.canonicalFile, f.parentFile.canonicalFile)
        assertEquals("${rec.id}.png", f.name) // stored under a generated id, never the shared name
        assertArrayEquals(png, f.readBytes())
        val perms = Files.getPosixFilePermissions(f.toPath())
        assertEquals(setOf(PosixFilePermission.OWNER_READ, PosixFilePermission.OWNER_WRITE), perms)
        assertEquals(listOf("${rec.id}.png", "${rec.id}.properties"), filesIn(s))
        val map = rec.toMap()
        assertEquals(setOf("id", "path", "displayName", "fileType", "mimeType", "sizeBytes", "sha256", "origin",
            "sourceApp", "batchId", "batchSize", "receivedAtMillis"), map.keys)
        assertEquals("png", map["fileType"]); assertEquals("share", map["origin"])
    }

    @Test fun recordsSurviveProcessDeath() {
        val dir = tmp.root.resolve("shared_incoming")
        val rec = importer(store(dir)).importBatch(listOf(TestSource(Samples.pdf, "t.pdf", "application/pdf")),
            Origin.OPEN_WITH, null).accepted.single()
        val reopened = store(dir) // new instance = app restarted after being killed
        assertEquals(listOf(rec), reopened.all())
    }

    @Test fun oversizedFilesAreRefusedBeforeOrDuringCopy() {
        val s = store()
        // declared too large: refused without opening the stream
        val declared = TestSource(Samples.pdf, "big.pdf", "application/pdf", size = ShareRules.MAX_BYTES + 1)
        val r1 = importer(s).importBatch(listOf(declared), Origin.SHARE, null)
        assertEquals("file_too_large", r1.rejected.single().code); assertFalse(declared.opened)
        // size unknown, or provider claims 1 KB: stopped while copying, partial copy removed
        for (claimed in listOf(null, 1024L)) {
            val endless = EndlessSource("application/pdf", claimed)
            val r = importer(s, max = 2L * 1024 * 1024).importBatch(listOf(endless), Origin.SHARE, null)
            assertEquals("file_too_large", r.rejected.single().code)
            assertTrue("read ${endless.served}", endless.served <= 2L * 1024 * 1024 + 64 * 1024)
        }
        assertEquals(emptyList<String>(), filesIn(s))
    }

    @Test fun exactlyAtTheLimitIsAccepted() {
        val s = store()
        val bytes = Samples.pdf.copyOf(1024 * 1024)
        System.arraycopy("%%EOF".toByteArray(), 0, bytes, bytes.size - 5, 5)
        val r = importer(s, max = 1024L * 1024).importBatch(listOf(TestSource(bytes, "t.pdf", "application/pdf")), Origin.SHARE, null)
        assertEquals(1, r.accepted.size)
    }

    @Test fun unreadableExpiredOrUnsafeSourcesLeaveNothingBehind() {
        val s = store()
        val expired = TestSource(Samples.pdf, "t.pdf", "application/pdf", failOpen = SecurityException("grant revoked"))
        val gone = TestSource(Samples.pdf, "t.pdf", "application/pdf", failOpen = java.io.FileNotFoundException())
        val fileUri = TestSource(Samples.pdf, "t.pdf", "application/pdf", scheme = "file", authority = null)
        val ownProvider = TestSource(Samples.pdf, "t.pdf", "application/pdf", authority = "pk.edu.smarttimetable.fileprovider")
        val r = importer(s).importBatch(listOf(expired, gone, fileUri, ownProvider), Origin.SHARE, null)
        assertEquals(listOf("file_unreadable", "file_unreadable", "unsafe_source", "unsafe_source"), r.rejected.map { it.code })
        assertFalse("file:// must never be read", fileUri.opened)
        assertFalse("own provider must never be read", ownProvider.opened)
        assertEquals(emptyList<String>(), filesIn(s))
    }

    @Test fun emptyAndDisguisedFilesAreRejectedAfterCopyAndRemoved() {
        val s = store()
        val r = importer(s).importBatch(listOf(
            TestSource(ByteArray(0), "t.pdf", "application/pdf", size = null),
            TestSource(Samples.exe, "timetable.pdf", "application/pdf"),
            TestSource(Samples.exe, "setup.exe", "application/x-msdownload"),
        ), Origin.SHARE, null)
        assertEquals(listOf("empty_file", "content_mismatch", "unsupported_file_type"), r.rejected.map { it.code })
        assertEquals(emptyList<String>(), filesIn(s))
    }

    @Test fun sharingTheSameFileAgainReusesThePendingCopy() {
        val s = store()
        val jpg = Samples.image("jpg")
        val first = importer(s).importBatch(listOf(TestSource(jpg, "a.jpg", "image/jpeg")), Origin.SHARE, null)
        val second = importer(s).importBatch(listOf(TestSource(jpg, "copy of a.jpg", "image/jpeg")), Origin.SHARE, null)
        assertEquals(first.accepted.single().id, second.accepted.single().id)
        assertEquals(setOf(first.accepted.single().id), second.alreadyPending)
        assertEquals(2, filesIn(s).size) // one copy + one record
    }

    @Test fun multiFileShareKeepsFirstFiveAndReportsTheRest() {
        val s = store()
        val sources = (0 until 7).map { TestSource(Samples.image("png", seed = it), "page$it.png", "image/png") }
        val r = importer(s).importBatch(sources, Origin.SHARE, "com.google.android.apps.photos")
        assertEquals(5, r.accepted.size)
        assertTrue(r.accepted.all { it.batchId == r.batchId && it.batchSize == 5 })
        assertEquals("too_many_files", r.rejected.single().code)
        assertEquals(5, s.all().size)
    }

    @Test fun mixedBatchAcceptsSupportedAndExplainsTheRest() {
        val r = importer().importBatch(listOf(
            TestSource(Samples.xlsx(), "tt.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            TestSource("hello".toByteArray(), "notes.txt", "text/plain"),
        ), Origin.SHARE, null)
        assertEquals(ShareRules.Kind.XLSX, r.accepted.single().kind)
        assertEquals("unsupported_file_type", r.rejected.single().code)
        assertEquals("notes.txt", r.rejected.single().displayName)
    }

    @Test fun shareWithoutFilesIsExplained() {
        val r = importer().importBatch(emptyList(), Origin.SHARE, null)
        assertEquals("not_a_file", r.rejected.single().code)
    }

    @Test fun cleanupRemovesExpiredOrphanedAndExcessFiles() {
        val s = store()
        val imp = importer(s)
        val old = imp.importBatch(listOf(TestSource(Samples.csv, "old.csv", "text/csv")), Origin.SHARE, null).accepted.single()
        clock += ShareRules.PENDING_TTL_MILLIS + 1
        val fresh = imp.importBatch(listOf(TestSource(Samples.pdf, "new.pdf", "application/pdf")), Origin.SHARE, null).accepted.single()
        File(s.dir, "deadbeef.pdf").writeBytes(byteArrayOf(1)) // orphan without record
        val stalePart = File(s.dir, "0123.part").apply { writeBytes(byteArrayOf(1)); setLastModified(clock - 2 * 3600_000) }
        val activePart = File(s.dir, "4567.part").apply { writeBytes(byteArrayOf(1)); setLastModified(clock) }
        assertEquals(3, s.cleanup()) // expired record (file + metadata), orphan, stale partial copy
        assertEquals(listOf(fresh), s.all())
        assertNull(s.find(old.id)); assertFalse(stalePart.exists()); assertTrue("copy in progress", activePart.exists())
        // more than MAX_PENDING_FILES: the oldest go
        activePart.delete()
        repeat(ShareRules.MAX_PENDING_FILES + 2) { i ->
            clock += 1000
            imp.importBatch(listOf(TestSource(Samples.image("png", seed = 100 + i), "p$i.png", "image/png")), Origin.SHARE, null)
        }
        s.cleanup()
        assertEquals(ShareRules.MAX_PENDING_FILES, s.all().size)
        assertNull("oldest removed first", s.find(fresh.id))
    }

    @Test fun deleteOnlyAcceptsGeneratedIds() {
        val s = store()
        val rec = importer(s).importBatch(listOf(TestSource(Samples.pdf, "t.pdf", "application/pdf")), Origin.SHARE, null).accepted.single()
        val outside = tmp.newFile("victim.properties")
        assertFalse(s.delete("../victim"))
        assertTrue(outside.exists())
        assertTrue(s.delete(rec.id))
        assertEquals(emptyList<String>(), filesIn(s))
    }

    @Test fun sourceAppIsSanitised() {
        assertEquals("com.whatsapp", ShareImporter.cleanPackage(" com.whatsapp "))
        assertNull(ShareImporter.cleanPackage("com.whatsapp; rm -rf"))
        assertNull(ShareImporter.cleanPackage("whatsapp"))
        assertNull(ShareImporter.cleanPackage(null))
    }

    @Test fun batchResultMapForFlutter() {
        val r = importer().importBatch(listOf(TestSource(Samples.pdf, "t.pdf", "application/pdf"),
            TestSource(Samples.exe, "x.exe", null)), Origin.SHARE, null)
        val m = r.toMap()
        assertEquals(setOf("batchId", "accepted", "rejected", "alreadyPending"), m.keys)
        @Suppress("UNCHECKED_CAST") val rejected = m["rejected"] as List<Map<String, Any?>>
        assertEquals("unsupported_file_type", rejected.single()["code"])
        assertNotNull(rejected.single()["message"])
        if (r.accepted.isEmpty()) fail("pdf should be accepted")
    }
}
