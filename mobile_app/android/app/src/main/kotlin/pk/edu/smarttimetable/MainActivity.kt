package pk.edu.smarttimetable

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.os.Handler
import android.os.Looper
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodChannel
import pk.edu.smarttimetable.reminders.AndroidReminders
import pk.edu.smarttimetable.reminders.ReminderEngine
import pk.edu.smarttimetable.reminders.ReminderStatus
import pk.edu.smarttimetable.reminders.SyncResult
import pk.edu.smarttimetable.share.AndroidContentSource
import pk.edu.smarttimetable.share.AndroidShareIntents
import pk.edu.smarttimetable.share.Origin
import pk.edu.smarttimetable.share.PendingShareStore
import pk.edu.smarttimetable.share.ShareBatchResult
import pk.edu.smarttimetable.share.ShareImporter
import pk.edu.smarttimetable.share.ShareRejection
import java.io.File
import java.util.UUID
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * Flutter host + Android "Share with" / "Open with" entry point (Phase 03).
 *
 * The app only ever sees files the user explicitly shares with it: there is no background service,
 * no storage permission and no observation of other apps.
 *
 * Channels (mirrored in lib/core/share/share_channel.dart):
 *  * MethodChannel `pk.edu.smarttimetable/share`: getPending, delete(id), cleanup, pick (in-app file chooser:
 *    Files / Downloads / Gallery; the chosen file goes through the same copy + check as a shared one)
 *  * EventChannel  `pk.edu.smarttimetable/share/events`: {type: "importing"} then {type: "batch", ...}
 *  * MethodChannel `pk.edu.smarttimetable/reminders` (Phase 09, lib/core/reminders/reminder_channel.dart):
 *    sync, cancelUser, status, rescheduleAll, test, openNotificationSettings, openExactAlarmSettings,
 *    takeOpened; and to Dart: opened(sessionId) when a reminder is tapped while the app runs.
 */
class MainActivity : FlutterActivity() {
    private companion object {
        const val REQ_PICK_FILE = 0x5354 // arbitrary; must not clash with other onActivityResult users
    }

    private val main = Handler(Looper.getMainLooper())
    private val io: ExecutorService = Executors.newSingleThreadExecutor()
    private lateinit var store: PendingShareStore
    private var events: EventChannel.EventSink? = null
    private val queued = mutableListOf<Map<String, Any?>>() // events produced before Flutter listened
    private var reminders: MethodChannel? = null
    private var openedSession: String? = null // a tapped reminder, until Flutter takes it
    private val engine: ReminderEngine by lazy { AndroidReminders.engine(this) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = PendingShareStore(File(filesDir, "shared_incoming"))
        io.execute { runCatching { store.cleanup() } }
        AndroidReminders.ensureChannel(this)
        captureReminder(intent)
        // After a configuration change or process restore the intent was already imported.
        if (savedInstanceState == null) handle(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (captureReminder(intent)) openedSession?.let { reminders?.invokeMethod("opened", it) }
        handle(intent) // app already running (launchMode singleTask): a new share arrives here
    }

    override fun onResume() {
        super.onResume()
        // back from Settings: notifications or exact alarms may have been allowed (or denied) meanwhile
        io.execute { runCatching { engine.rescheduleAll() } }
    }

    private fun captureReminder(intent: Intent?): Boolean {
        if (intent?.action != AndroidReminders.ACTION_OPEN) return false
        openedSession = intent.getStringExtra(AndroidReminders.EXTRA_SESSION)
        setIntent(Intent(Intent.ACTION_MAIN))
        return openedSession != null
    }

    private fun SyncResult.toMap(): Map<String, Any?> = mapOf("user_id" to userId, "total" to total,
        "scheduled" to scheduled, "kept" to kept, "cancelled" to cancelled, "blocked" to blocked,
        "merged_or_duplicate" to mergedOrDuplicate, "invalid" to invalid, "permission" to permission, "exact" to exact)

    private fun ReminderStatus.toMap(): Map<String, Any?> = mapOf("user_id" to userId, "total" to total,
        "scheduled" to scheduled, "blocked" to blocked, "next_fire_at" to nextFireAt, "next_subject" to nextSubject,
        "permission" to permission, "exact" to exact)

    private fun remindersChannel(messenger: io.flutter.plugin.common.BinaryMessenger) {
        val ch = MethodChannel(messenger, "pk.edu.smarttimetable/reminders")
        reminders = ch
        ch.setMethodCallHandler { call, result ->
            fun <T> work(block: () -> T) = io.execute {
                val r = runCatching(block)
                main.post {
                    r.fold({ result.success(it) }, { result.error("reminders_failed", it.message ?: "failed", null) })
                }
            }
            val user = call.argument<String>("user_id")
            when (call.method) {
                "sync" -> {
                    val items = call.argument<List<Map<String, Any?>>>("reminders")
                    if (user.isNullOrBlank() || items == null) result.error("bad_args", "user_id and reminders", null)
                    else work { engine.sync(user, items, call.argument<Boolean>("enabled") ?: true).toMap() }
                }
                "cancelUser" -> if (user.isNullOrBlank()) result.error("bad_args", "user_id required", null)
                    else work { engine.cancelUser(user) }
                "status" -> if (user.isNullOrBlank()) result.error("bad_args", "user_id required", null)
                    else work { engine.status(user).toMap() }
                "rescheduleAll" -> work { engine.rescheduleAll() }
                "test" -> work { engine.testNotification(call.argument<Int>("lead") ?: 30) }
                "takeOpened" -> { result.success(openedSession); openedSession = null }
                "openNotificationSettings" -> result.success(openSettings(
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O)
                        Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName)
                    else Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName"))))
                "openExactAlarmSettings" -> result.success(
                    Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && openSettings(
                        Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM, Uri.parse("package:$packageName"))))
                else -> result.notImplemented()
            }
        }
    }

    private fun openSettings(intent: Intent): Boolean = runCatching { startActivity(intent) }.isSuccess

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        val messenger = flutterEngine.dartExecutor.binaryMessenger
        remindersChannel(messenger)
        MethodChannel(messenger, "pk.edu.smarttimetable/share").setMethodCallHandler { call, result ->
            when (call.method) {
                "getPending" -> io.execute {
                    val list = runCatching { store.all().map { it.toMap() } }.getOrDefault(emptyList())
                    main.post { result.success(list) }
                }
                "delete" -> {
                    val id = call.argument<String>("id")
                    if (id == null) result.error("bad_args", "id required", null)
                    else io.execute { val ok = store.delete(id); main.post { result.success(ok) } }
                }
                "cleanup" -> io.execute { val n = store.cleanup(); main.post { result.success(n) } }
                "pick" -> result.success(launchPicker())
                else -> result.notImplemented()
            }
        }
        EventChannel(messenger, "pk.edu.smarttimetable/share/events").setStreamHandler(object : EventChannel.StreamHandler {
            override fun onListen(arguments: Any?, sink: EventChannel.EventSink) {
                events = sink
                queued.forEach(sink::success)
                queued.clear()
            }

            override fun onCancel(arguments: Any?) {
                events = null
            }
        })
    }

    private fun emit(event: Map<String, Any?>) {
        android.util.Log.i(
            "TimetableImport",
            "Event ${event["type"]}: ${if (events != null) "sent to Flutter" else "queued, no listener"}"
        )
        events?.success(event) ?: queued.add(event)
    }

    private fun handle(intent: Intent?) {
        if (!AndroidShareIntents.isShare(intent)) return
        val share = intent!!
        // A sender that puts a malformed extra into its intent must not take the app down.
        val uris = runCatching { AndroidShareIntents.uris(share) }.getOrDefault(emptyList())
        val origin = AndroidShareIntents.origin(share)
        val sourceApp = runCatching { AndroidShareIntents.sourceApp(referrer) }.getOrNull()
        // Never import the same intent twice (rotation, returning from Recents).
        setIntent(Intent(Intent.ACTION_MAIN))
        importUris(uris, share.type, origin, sourceApp)
    }

    /**
     * Copies the given content:// URIs into private storage and reports the result to Flutter.
     * Used by "Share with" / "Open with" and by the in-app file chooser, so all three behave the same.
     */
    private fun importUris(uris: List<Uri>, intentType: String?, origin: Origin, sourceApp: String?) {
        val sources = uris.map { AndroidContentSource(contentResolver, it, intentType) }

        // Diagnostic information only: never log the full URI or file contents.
        if (uris.isEmpty()) {
            android.util.Log.w("TimetableImport", "No file URI received; origin=$origin, intentMime=$intentType")
        } else {
            uris.forEachIndexed { index, uri ->
                val mime = runCatching { contentResolver.getType(uri) }
                    .getOrNull() ?: intentType ?: "unknown"
                android.util.Log.i(
                    "TimetableImport",
                    "Received item #${index + 1}: authority=${uri.authority}, mime=$mime"
                )
            }
        }

        emit(mapOf("type" to "importing", "count" to sources.size))

        // Copy immediately while Android's temporary read permission is available.
        io.execute {
            val batch = try {
                ShareImporter(packageName, store).importBatch(sources, origin, sourceApp)
                    .also {
                        android.util.Log.i(
                            "TimetableImport",
                            "Import completed: accepted=${it.accepted.size}, rejected=${it.rejected.size}"
                        )
                    }
            } catch (e: Throwable) {
                android.util.Log.e(
                    "TimetableImport",
                    "Import failed: ${e.javaClass.simpleName}: ${e.message}",
                    e
                )
                ShareBatchResult(
                    UUID.randomUUID().toString().replace("-", ""),
                    emptyList(),
                    listOf(ShareRejection.unreadable(null)),
                    emptySet()
                )
            }

            main.post { emit(mapOf("type" to "batch") + batch.toMap()) }
        }
    }

    /** Opens Android's system file chooser for PDF, images, Excel and CSV timetable files. */
    private fun launchPicker(): Boolean {
        val pick = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "*/*"
            putExtra(
                Intent.EXTRA_MIME_TYPES,
                arrayOf(
                    "application/pdf",
                    "image/jpeg",
                    "image/png",
                    "application/vnd.ms-excel",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "text/csv",
                    "application/csv",
                    "text/comma-separated-values"
                )
            )
        }

        return runCatching {
            startActivityForResult(pick, REQ_PICK_FILE)
        }.onFailure {
            android.util.Log.e(
                "TimetableImport",
                "File picker failed: ${it.javaClass.simpleName}: ${it.message}",
                it
            )
        }.isSuccess
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ_PICK_FILE) return
        android.util.Log.i(
            "TimetableImport",
            "Picker result: code=$resultCode, hasData=${data?.data != null}, clipCount=${data?.clipData?.itemCount ?: 0}"
        )
        if (resultCode != Activity.RESULT_OK) return // cancelled
        // OK without a usable URI is a failure: importUris reports an empty list to Flutter as a rejection.
        val uris = data?.let { runCatching { AndroidShareIntents.pickedUris(it) }.getOrNull() }.orEmpty()
        // The provider's own type is authoritative (null here: the chooser has no intent type to fall back on).
        importUris(uris, null, Origin.PICKER, null)
    }

    override fun onDestroy() {
        io.shutdown() // queued copies finish; nothing new is accepted
        super.onDestroy()
    }
}
