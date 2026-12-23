package pk.edu.smarttimetable.share

import android.content.ContentResolver
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Parcelable
import android.provider.OpenableColumns
import java.io.InputStream

/**
 * Android adapters around the pure share core. Kept deliberately thin: every decision lives in
 * ShareRules / ShareImporter, which are unit-tested on the JVM.
 */
class AndroidContentSource(
    private val resolver: ContentResolver,
    private val uri: Uri,
    private val intentType: String?,
) : ContentSource {
    override val scheme: String? get() = uri.scheme
    override val authority: String? get() = uri.authority

    // The provider's type is authoritative; the intent's type may be a wildcard ("image/*", "*/*").
    override val declaredMime: String?
        get() = runCatching { resolver.getType(uri) }.getOrNull()
            ?: intentType?.takeUnless { it.contains('*') }

    private val columns by lazy {
        runCatching {
            resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c ->
                if (!c.moveToFirst()) return@use null to null
                val ni = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                val si = c.getColumnIndex(OpenableColumns.SIZE)
                val name = if (ni >= 0 && !c.isNull(ni)) c.getString(ni) else null
                val size = if (si >= 0 && !c.isNull(si)) c.getLong(si) else null
                name to size
            }
        }.getOrNull() ?: (null to null)
    }

    override fun displayName(): String? = columns.first ?: uri.lastPathSegment
    override fun declaredSize(): Long? = columns.second
    override fun open(): InputStream =
        resolver.openInputStream(uri) ?: throw java.io.FileNotFoundException("provider returned no stream")
}

object AndroidShareIntents {
    val ACTIONS = setOf(Intent.ACTION_SEND, Intent.ACTION_SEND_MULTIPLE, Intent.ACTION_VIEW)

    /** True for intents this app must import. Re-launches from Recents replay the original share intent. */
    fun isShare(intent: Intent?): Boolean =
        intent != null && intent.action in ACTIONS &&
            (intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) == 0

    fun origin(intent: Intent): Origin = if (intent.action == Intent.ACTION_VIEW) Origin.OPEN_WITH else Origin.SHARE

    /** Every content URI carried by the intent (EXTRA_STREAM, ClipData, data), without duplicates. */
    fun uris(intent: Intent): List<Uri> {
        val out = LinkedHashSet<Uri>()
        when (intent.action) {
            Intent.ACTION_SEND -> parcelable(intent, Intent.EXTRA_STREAM)?.let(out::add)
            Intent.ACTION_SEND_MULTIPLE -> parcelableList(intent, Intent.EXTRA_STREAM).forEach(out::add)
            Intent.ACTION_VIEW -> intent.data?.let(out::add)
        }
        // Android copies EXTRA_STREAM into ClipData (that is what carries the read grant); some senders use only ClipData.
        intent.clipData?.let { clip -> for (i in 0 until clip.itemCount) clip.getItemAt(i).uri?.let(out::add) }
        return out.toList()
    }

    /** URIs returned by the system file chooser (ACTION_OPEN_DOCUMENT): `data`, or ClipData when several. */
    fun pickedUris(result: Intent): List<Uri> {
        val out = LinkedHashSet<Uri>()
        result.data?.let(out::add)
        result.clipData?.let { clip -> for (i in 0 until clip.itemCount) clip.getItemAt(i).uri?.let(out::add) }
        return out.toList()
    }

    /** Package of the sending app when Android reports it (diagnostics label only; never trusted for security). */
    fun sourceApp(referrer: Uri?): String? =
        referrer?.takeIf { it.scheme == "android-app" }?.host

    @Suppress("DEPRECATION")
    private fun parcelable(intent: Intent, key: String): Uri? =
        if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(key, Uri::class.java)
        else intent.getParcelableExtra<Parcelable>(key) as? Uri

    @Suppress("DEPRECATION")
    private fun parcelableList(intent: Intent, key: String): List<Uri> =
        if (Build.VERSION.SDK_INT >= 33) intent.getParcelableArrayListExtra(key, Uri::class.java).orEmpty()
        else intent.getParcelableArrayListExtra<Parcelable>(key).orEmpty().filterIsInstance<Uri>()
}
