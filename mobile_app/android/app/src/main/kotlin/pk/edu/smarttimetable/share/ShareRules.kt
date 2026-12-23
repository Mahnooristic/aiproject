package pk.edu.smarttimetable.share

/**
 * Supported formats and the rules applied to a shared file BEFORE it is copied or uploaded.
 *
 * Pure Kotlin (no Android imports) so it runs in JVM unit tests. The same rules exist in the backend
 * (`app/modules/uploads/validation.py`) and in `sta_core` (Dart); `tests/integration/test_cross_language_rules.py`
 * fails if the three disagree. The backend repeats every check, so these exist to give the user an
 * immediate, clear answer and to avoid copying or uploading files that would be refused anyway.
 */
object ShareRules {
    /** Per-file limit; equals the backend's MAX_UPLOAD_MB default. */
    const val MAX_BYTES: Long = 25L * 1024 * 1024

    /** How many files of one multi-file share are kept for the user to choose from. */
    const val MAX_ITEMS_PER_SHARE = 5

    /** Copied files waiting for upload (e.g. while logged out) are kept this long. */
    const val PENDING_TTL_MILLIS: Long = 72L * 60 * 60 * 1000

    /** At most this many pending files are kept; the oldest go first. */
    const val MAX_PENDING_FILES = 10

    enum class Kind(val mime: String, val extension: String) {
        PDF("application/pdf", "pdf"),
        XLS("application/vnd.ms-excel", "xls"),
        XLSX("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"),
        CSV("text/csv", "csv"),
        JPEG("image/jpeg", "jpg"),
        PNG("image/png", "png"),
    }

    val SUPPORTED_EXTENSIONS: Map<String, Kind> = mapOf(
        "pdf" to Kind.PDF, "xls" to Kind.XLS, "xlsx" to Kind.XLSX, "csv" to Kind.CSV,
        "jpg" to Kind.JPEG, "jpeg" to Kind.JPEG, "png" to Kind.PNG,
    )

    /** MIME types that sending apps actually report (WhatsApp, Files, Drive, Gallery, Excel exporters). */
    val ACCEPTED_MIME: Map<String, Kind> = mapOf(
        "application/pdf" to Kind.PDF, "application/x-pdf" to Kind.PDF,
        "application/vnd.ms-excel" to Kind.XLS, "application/msexcel" to Kind.XLS,
        "application/x-msexcel" to Kind.XLS, "application/x-excel" to Kind.XLS, "application/excel" to Kind.XLS,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" to Kind.XLSX,
        "text/csv" to Kind.CSV, "text/comma-separated-values" to Kind.CSV, "application/csv" to Kind.CSV,
        "text/x-csv" to Kind.CSV, "application/x-csv" to Kind.CSV,
        "image/jpeg" to Kind.JPEG, "image/jpg" to Kind.JPEG, "image/pjpeg" to Kind.JPEG,
        "image/png" to Kind.PNG,
    )

    /** Declared types that say nothing about the content: the bytes decide. */
    val GENERIC_MIME = setOf("", "application/octet-stream", "binary/octet-stream", "application/unknown", "*/*", "text/plain")

    /** A dot inside a title is not an extension: "Timetable V-4. Fall 2026", "BCS timetable v1.2". */
    private val EXTENSION = Regex("(?!v?[0-9]+$)[a-z0-9]{1,8}")

    fun extensionOf(name: String): String {
        val dot = name.lastIndexOf('.')
        val ext = if (dot > 0) name.substring(dot + 1).lowercase() else ""
        return if (EXTENSION.matches(ext)) ext else ""
    }

    fun normaliseMime(mime: String?): String = (mime ?: "").substringBefore(';').trim().lowercase()

    /**
     * Decision from name and declared type only (before reading any bytes).
     * Returns null when nothing rules the file out (the content check decides), or a rejection.
     */
    fun precheck(displayName: String, declaredMime: String?, declaredSize: Long?): ShareRejection? {
        val ext = extensionOf(displayName)
        val mime = normaliseMime(declaredMime)
        if (ext.isNotEmpty() && ext !in SUPPORTED_EXTENSIONS) return ShareRejection.unsupported(displayName)
        if (mime !in GENERIC_MIME && mime !in ACCEPTED_MIME) return ShareRejection.unsupported(displayName)
        if (declaredSize != null && declaredSize == 0L) return ShareRejection.empty(displayName)
        if (declaredSize != null && declaredSize > MAX_BYTES) return ShareRejection.tooLarge(displayName)
        return null
    }

    /** Kind from the first bytes; `null` = no binary signature (may still be CSV text). */
    fun sniff(head: ByteArray): Kind? {
        fun startsWith(vararg b: Int) = head.size >= b.size && b.indices.all { head[it] == b[it].toByte() }
        if (indexOf(head, "%PDF-".toByteArray(), 1024) >= 0) return Kind.PDF
        if (startsWith(0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A)) return Kind.PNG
        if (startsWith(0xFF, 0xD8, 0xFF)) return Kind.JPEG
        if (startsWith(0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1)) return Kind.XLS
        if (startsWith(0x50, 0x4B, 0x03, 0x04)) return Kind.XLSX // zip; the server verifies it is a workbook
        return null
    }

    /** CSV has no signature: plausible text (UTF-8 / UTF-16 with BOM / single-byte) with a delimiter. */
    fun looksLikeCsv(head: ByteArray): Boolean {
        if (head.isEmpty()) return false
        val text: String = when {
            head.size >= 2 && ((head[0] == 0xFF.toByte() && head[1] == 0xFE.toByte()) ||
                (head[0] == 0xFE.toByte() && head[1] == 0xFF.toByte())) ->
                String(head, 0, head.size / 2 * 2, Charsets.UTF_16)
            head.any { it == 0.toByte() } -> return false
            else -> String(head, Charsets.UTF_8)
        }
        val printable = text.count { !it.isISOControl() || it == '\n' || it == '\r' || it == '\t' }
        if (text.isBlank() || printable.toDouble() / text.length < 0.95) return false
        return text.lineSequence().take(20).any { line -> line.contains(',') || line.contains(';') || line.contains('\t') }
    }

    /** Final decision from name, declared MIME and content. */
    fun decide(displayName: String, declaredMime: String?, head: ByteArray): Result<Kind> {
        val extKind = SUPPORTED_EXTENSIONS[extensionOf(displayName)]
        val mimeKind = ACCEPTED_MIME[normaliseMime(declaredMime)]
        val kind = sniff(head) ?: if (looksLikeCsv(head)) Kind.CSV else
            return Result.failure(
                if (extKind != null || mimeKind != null) ShareRejection.mismatch(displayName)
                else ShareRejection.unsupported(displayName),
            )
        for (claimed in listOfNotNull(extKind, mimeKind)) {
            val excelMixup = setOf(claimed, kind) == setOf(Kind.XLS, Kind.XLSX) // common export mistake
            if (claimed != kind && !excelMixup) return Result.failure(ShareRejection.mismatch(displayName))
        }
        return Result.success(kind)
    }

    /** Display name only: files are stored under generated ids, never under this name. */
    fun sanitizeDisplayName(raw: String?, kind: Kind? = null, maxLen: Int = 150): String {
        var name = java.text.Normalizer.normalize((raw ?: "").replace('\\', '/').substringAfterLast('/'),
            java.text.Normalizer.Form.NFC)
        name = name.filter { ch ->
            val t = Character.getType(ch)
            t != Character.CONTROL.toInt() && t != Character.FORMAT.toInt() &&
                t != Character.SURROGATE.toInt() && t != Character.PRIVATE_USE.toInt() && t != Character.UNASSIGNED.toInt()
        }
        name = name.replace(Regex("\\s+"), " ").trim(' ', '.')
        if (name.isEmpty()) name = "shared-file" + (kind?.let { ".${it.extension}" } ?: "")
        if (kind != null && extensionOf(name) !in SUPPORTED_EXTENSIONS) name = "$name.${kind.extension}"
        if (name.length > maxLen) {
            val ext = extensionOf(name)
            name = if (ext.isNotEmpty() && ext.length <= 5) {
                name.substring(0, maxLen - ext.length - 1).trimEnd() + "." + ext
            } else {
                name.substring(0, maxLen)
            }
        }
        return name
    }

    private fun indexOf(haystack: ByteArray, needle: ByteArray, within: Int): Int {
        val end = minOf(haystack.size, within) - needle.size
        for (i in 0..end) {
            if (needle.indices.all { haystack[i + it] == needle[it] }) return i
        }
        return -1
    }
}

/** Why a shared item was not accepted. `code` values match the backend's error codes. */
class ShareRejection(val code: String, val userMessage: String, val displayName: String?) : Exception(userMessage) {
    companion object {
        fun unsupported(name: String?) = ShareRejection(
            "unsupported_file_type",
            "This file type is not supported. Share a PDF, Excel (XLS/XLSX), CSV, JPG or PNG timetable.", name,
        )
        fun mismatch(name: String?) = ShareRejection(
            "content_mismatch", "The file's content does not match its type. Share the original timetable file.", name,
        )
        fun tooLarge(name: String?) = ShareRejection(
            "file_too_large", "This file is larger than ${ShareRules.MAX_BYTES / (1024 * 1024)} MB.", name,
        )
        fun empty(name: String?) = ShareRejection("empty_file", "The shared file is empty.", name)
        fun unreadable(name: String?) = ShareRejection(
            "file_unreadable", "The file could not be read. Open it in the sending app and share it again.", name,
        )
        fun unsafeSource(name: String?) = ShareRejection(
            "unsafe_source", "This file cannot be accepted from this location. Share it from the app that holds it.", name,
        )
        fun noSpace(name: String?) = ShareRejection(
            "no_space", "Not enough free storage to receive this file. Free some space and share it again.", name,
        )
        fun notAFile() = ShareRejection(
            "not_a_file", "Only files can be shared with Smart Timetable AI (not text or links).", null,
        )
        fun tooMany(extra: Int) = ShareRejection(
            "too_many_files",
            "Only the first ${ShareRules.MAX_ITEMS_PER_SHARE} files were received; $extra more were ignored.", null,
        )
    }
}

/**
 * Where a URI may come from. Only `content://` URIs from OTHER apps are accepted:
 * * `file://` is refused: it bypasses Android's permission model and could point at this app's own
 *   private files (a malicious sender could make the app upload its own token store).
 * * `content://` URIs of this app's own providers are refused for the same reason.
 */
object UriSafety {
    fun check(scheme: String?, authority: String?, ownPackage: String): ShareRejection? {
        if (scheme?.lowercase() != "content") return ShareRejection.unsafeSource(null)
        val a = authority?.lowercase() ?: return ShareRejection.unsafeSource(null)
        val own = ownPackage.lowercase()
        if (a == own || a.startsWith("$own.") || a.startsWith("$own:")) return ShareRejection.unsafeSource(null)
        return null
    }
}
