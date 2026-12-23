package pk.edu.smarttimetable.share

import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.security.MessageDigest
import java.util.Properties
import java.util.UUID

/** One item of an incoming share, as seen through Android's ContentResolver (adapter in AndroidContentSource.kt). */
interface ContentSource {
    val scheme: String?
    val authority: String?
    val declaredMime: String?

    /** OpenableColumns.DISPLAY_NAME, or null. */
    fun displayName(): String?

    /** OpenableColumns.SIZE, or null when the provider does not know it (it may also be wrong). */
    fun declaredSize(): Long?

    /** Throws SecurityException / IOException when the grant expired or the file is gone. */
    fun open(): InputStream
}

/** Where a file came from. `wire` values are the backend's `source` field (share | open_with | picker). */
enum class Origin(val wire: String) { SHARE("share"), OPEN_WITH("open_with"), PICKER("picker") }

/** A file copied into the app's private storage, waiting to be uploaded. */
data class SharedFileRecord(
    val id: String,
    val path: String,
    val displayName: String,
    val kind: ShareRules.Kind,
    val sizeBytes: Long,
    val sha256: String,
    val origin: Origin,
    val sourceApp: String?,
    val batchId: String,
    val batchSize: Int,
    val receivedAtMillis: Long,
) {
    /** Map sent over the Flutter method channel (keys mirror sta_core's SharedFile.fromMap). */
    fun toMap(): Map<String, Any?> = mapOf(
        "id" to id, "path" to path, "displayName" to displayName, "fileType" to kind.name.lowercase(),
        "mimeType" to kind.mime, "sizeBytes" to sizeBytes, "sha256" to sha256, "origin" to origin.wire,
        "sourceApp" to sourceApp, "batchId" to batchId, "batchSize" to batchSize, "receivedAtMillis" to receivedAtMillis,
    )

    internal fun toProperties() = Properties().apply {
        setProperty("id", id); setProperty("path", path); setProperty("displayName", displayName)
        setProperty("kind", kind.name); setProperty("sizeBytes", sizeBytes.toString()); setProperty("sha256", sha256)
        setProperty("origin", origin.name); sourceApp?.let { setProperty("sourceApp", it) }
        setProperty("batchId", batchId); setProperty("batchSize", batchSize.toString())
        setProperty("receivedAtMillis", receivedAtMillis.toString())
    }

    companion object {
        internal fun fromProperties(p: Properties): SharedFileRecord? = runCatching {
            SharedFileRecord(
                id = p.getProperty("id")!!, path = p.getProperty("path")!!, displayName = p.getProperty("displayName")!!,
                kind = ShareRules.Kind.valueOf(p.getProperty("kind")!!), sizeBytes = p.getProperty("sizeBytes")!!.toLong(),
                sha256 = p.getProperty("sha256")!!, origin = Origin.valueOf(p.getProperty("origin")!!),
                sourceApp = p.getProperty("sourceApp"), batchId = p.getProperty("batchId")!!,
                batchSize = p.getProperty("batchSize")!!.toInt(), receivedAtMillis = p.getProperty("receivedAtMillis")!!.toLong(),
            )
        }.getOrNull()
    }
}

/** Outcome of one share (possibly several files). */
data class ShareBatchResult(
    val batchId: String,
    val accepted: List<SharedFileRecord>,
    val rejected: List<ShareRejection>,
    /** Ids of accepted records that were already pending (the same bytes shared again before upload). */
    val alreadyPending: Set<String>,
) {
    fun toMap(): Map<String, Any?> = mapOf(
        "batchId" to batchId,
        "accepted" to accepted.map { it.toMap() },
        "rejected" to rejected.map { mapOf("code" to it.code, "message" to it.userMessage, "displayName" to it.displayName) },
        "alreadyPending" to alreadyPending.toList(),
    )
}

/**
 * Private, app-only storage of received files (`<filesDir>/shared_incoming`):
 * `<id>.<ext>` holds the bytes, `<id>.properties` the record. Survives process death, so a file shared
 * while logged out is still there after login. Nothing here is visible to other apps.
 */
class PendingShareStore(val dir: File, private val now: () -> Long = System::currentTimeMillis) {
    init {
        if (!dir.exists() && !dir.mkdirs()) throw IOException("cannot create $dir")
    }

    fun save(record: SharedFileRecord) {
        val meta = File(dir, "${record.id}.properties")
        val tmp = File(dir, "${record.id}.properties.tmp")
        FileOutputStream(tmp).use { record.toProperties().store(it, null) }
        if (!tmp.renameTo(meta)) throw IOException("cannot write $meta")
        ownerOnly(meta)
    }

    fun all(): List<SharedFileRecord> = dir.listFiles { f -> f.name.endsWith(".properties") }.orEmpty()
        .mapNotNull { f -> runCatching { Properties().apply { f.inputStream().use { load(it) } } }.getOrNull() }
        .mapNotNull { SharedFileRecord.fromProperties(it) }
        .filter { File(it.path).isFile }
        .sortedBy { it.receivedAtMillis }

    fun find(id: String): SharedFileRecord? = all().firstOrNull { it.id == id }

    fun findBySha(sha256: String): SharedFileRecord? = all().firstOrNull { it.sha256 == sha256 }

    fun delete(id: String): Boolean {
        if (!ID_RE.matches(id)) return false // never build paths from arbitrary strings
        val record = find(id)
        var deleted = File(dir, "$id.properties").delete()
        if (record != null) deleted = File(record.path).delete() || deleted
        dir.listFiles { f -> f.name.startsWith("$id.") }?.forEach { it.delete() }
        return deleted
    }

    /**
     * Removes expired records, records whose file vanished, orphan files, interrupted copies (`.part`)
     * and the oldest records above the limit. Returns how many entries were removed (a record and its
     * file count as one).
     */
    fun cleanup(ttlMillis: Long = ShareRules.PENDING_TTL_MILLIS, maxRecords: Int = ShareRules.MAX_PENDING_FILES): Int {
        var removed = 0
        val t = now()
        val records = all()
        val keep = records.filter { t - it.receivedAtMillis < ttlMillis }.takeLast(maxRecords)
        val keepIds = keep.map { it.id }.toSet()
        for (r in records) if (r.id !in keepIds && delete(r.id)) removed++
        val keepFiles = keep.flatMap { listOf(File(it.path).name, "${it.id}.properties") }.toSet()
        dir.listFiles().orEmpty().forEach { f ->
            val stalePart = f.name.endsWith(".part") && t - f.lastModified() > STALE_PART_MILLIS
            val orphan = !f.name.endsWith(".part") && f.name !in keepFiles
            if ((stalePart || orphan) && f.delete()) removed++
        }
        return removed
    }

    companion object {
        val ID_RE = Regex("^[0-9a-f]{32}$")
        const val STALE_PART_MILLIS = 60L * 60 * 1000

        fun ownerOnly(f: File) {
            f.setReadable(false, false); f.setReadable(true, true)
            f.setWritable(false, false); f.setWritable(true, true)
            f.setExecutable(false, false)
        }
    }
}

/**
 * Turns incoming shares into private copies. The URI read grant Android gives for a share is temporary,
 * so the bytes are copied right away (streamed, never fully in memory), hashed while copying, and size-capped
 * even when the provider reports no size or a wrong one.
 */
class ShareImporter(
    private val ownPackage: String,
    private val store: PendingShareStore,
    private val maxBytes: Long = ShareRules.MAX_BYTES,
    private val now: () -> Long = System::currentTimeMillis,
    private val newId: () -> String = { UUID.randomUUID().toString().replace("-", "") },
) {
    fun importBatch(sources: List<ContentSource>, origin: Origin, sourceApp: String?): ShareBatchResult {
        val batchId = newId()
        val rejected = mutableListOf<ShareRejection>()
        if (sources.isEmpty()) return ShareBatchResult(batchId, emptyList(), listOf(ShareRejection.notAFile()), emptySet())
        val taken = sources.take(ShareRules.MAX_ITEMS_PER_SHARE)
        if (sources.size > taken.size) rejected += ShareRejection.tooMany(sources.size - taken.size)
        val accepted = mutableListOf<SharedFileRecord>()
        val alreadyPending = mutableSetOf<String>()
        for (src in taken) {
            try {
                val (record, existing) = importOne(src, origin, sourceApp, batchId, taken.size)
                if (accepted.none { it.id == record.id }) accepted += record
                if (existing) alreadyPending += record.id
            } catch (r: ShareRejection) {
                rejected += r
            } catch (e: RuntimeException) {
                // A misbehaving provider (dead process, odd state) must reject this file, never crash the app
                // or leave the screen waiting for a result that never comes.
                rejected += ShareRejection.unreadable(runCatching { src.displayName() }.getOrNull())
            }
        }
        return ShareBatchResult(batchId, accepted, rejected, alreadyPending)
    }

    /** Returns (record, wasAlreadyPending). Throws ShareRejection. */
    fun importOne(src: ContentSource, origin: Origin, sourceApp: String?, batchId: String, batchSize: Int):
        Pair<SharedFileRecord, Boolean> {
        UriSafety.check(src.scheme, src.authority, ownPackage)?.let { throw it }
        val rawName = runCatching { src.displayName() }.getOrNull()
        val name = ShareRules.sanitizeDisplayName(rawName)
        val declaredSize = runCatching { src.declaredSize() }.getOrNull()?.takeIf { it >= 0 }
        ShareRules.precheck(name, src.declaredMime, declaredSize)?.let { throw it }
        if (declaredSize != null && store.dir.usableSpace in 0 until declaredSize + FREE_SPACE_MARGIN) {
            throw ShareRejection.noSpace(name)
        }

        val id = newId()
        val part = File(store.dir, "$id.part")
        val copy = try {
            src.open().use { input -> copyCapped(input, part, name) }
        } catch (r: ShareRejection) {
            part.delete(); throw r
        } catch (e: RuntimeException) { // includes SecurityException: expired or revoked URI grant
            part.delete(); throw ShareRejection.unreadable(name)
        } catch (e: IOException) {
            part.delete()
            throw if (store.dir.usableSpace < FREE_SPACE_MARGIN) ShareRejection.noSpace(name) else ShareRejection.unreadable(name)
        }
        if (copy.size == 0L) { part.delete(); throw ShareRejection.empty(name) }

        val kind = ShareRules.decide(name, src.declaredMime, copy.head).getOrElse { part.delete(); throw it }
        store.findBySha(copy.sha256)?.let { existing -> part.delete(); return existing to true }

        val target = File(store.dir, "$id.${kind.extension}")
        if (!part.renameTo(target)) { part.delete(); throw ShareRejection.unreadable(name) }
        PendingShareStore.ownerOnly(target)
        val record = SharedFileRecord(
            id = id, path = target.absolutePath, displayName = ShareRules.sanitizeDisplayName(rawName, kind), kind = kind,
            sizeBytes = copy.size, sha256 = copy.sha256, origin = origin, sourceApp = cleanPackage(sourceApp),
            batchId = batchId, batchSize = batchSize, receivedAtMillis = now(),
        )
        store.save(record)
        return record to false
    }

    private class Copy(val size: Long, val sha256: String, val head: ByteArray)

    private fun copyCapped(input: InputStream, target: File, name: String): Copy {
        val digest = MessageDigest.getInstance("SHA-256")
        val head = java.io.ByteArrayOutputStream(HEAD_BYTES)
        var total = 0L
        val buf = ByteArray(64 * 1024)
        FileOutputStream(target).use { out ->
            PendingShareStore.ownerOnly(target)
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                total += n
                if (total > maxBytes) throw ShareRejection.tooLarge(name) // provider lied about (or hid) the size
                if (head.size() < HEAD_BYTES) head.write(buf, 0, minOf(n, HEAD_BYTES - head.size()))
                digest.update(buf, 0, n)
                out.write(buf, 0, n)
            }
            out.fd.sync()
        }
        return Copy(total, digest.digest().joinToString("") { "%02x".format(it) }, head.toByteArray())
    }

    companion object {
        const val HEAD_BYTES = 8 * 1024
        const val FREE_SPACE_MARGIN = 16L * 1024 * 1024
        private val PACKAGE_RE = Regex("^[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z0-9_]+)+$")

        fun cleanPackage(p: String?): String? = p?.trim()?.takeIf { it.length <= 100 && PACKAGE_RE.matches(it) }
    }
}
