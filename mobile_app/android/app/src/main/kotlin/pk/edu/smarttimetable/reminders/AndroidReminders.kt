package pk.edu.smarttimetable.reminders

import android.Manifest
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import pk.edu.smarttimetable.MainActivity
import java.io.File
import java.util.concurrent.Executors

/*
 * Android adapter of the reminder core (Phase 09): AlarmManager alarms, the "Lecture reminders" notification
 * channel, the alarm receiver and the boot / clock-change receiver. All decisions are in ReminderCore.kt.
 */
object AndroidReminders {
    const val ACTION_FIRE = "pk.edu.smarttimetable.reminders.FIRE"
    const val ACTION_OPEN = "pk.edu.smarttimetable.reminders.OPEN"
    const val EXTRA_ID = "notification_id"
    const val EXTRA_SESSION = "reminder_session_id"
    private val worker = Executors.newSingleThreadExecutor()

    fun engine(ctx: Context): ReminderEngine {
        val app = ctx.applicationContext
        return ReminderEngine(ReminderStore(File(File(app.filesDir, "reminders"), "reminders.txt")),
            AndroidAlarms(app), AndroidNotifier(app))
    }

    /** Runs [work] off the main thread; receivers keep the process alive until it is done. */
    fun background(pending: BroadcastReceiver.PendingResult?, work: () -> Unit) {
        worker.execute {
            try { runCatching(work) } finally { pending?.finish() }
        }
    }

    /** Creates (or updates the name of) the channel. Safe to call often. */
    fun ensureChannel(ctx: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val nm = ctx.getSystemService(NotificationManager::class.java) ?: return
        val ch = NotificationChannel(ReminderText.CHANNEL_ID, ReminderText.CHANNEL_NAME,
            NotificationManager.IMPORTANCE_HIGH)
        ch.description = ReminderText.CHANNEL_DESCRIPTION
        ch.enableVibration(true)
        ch.setShowBadge(true)
        nm.createNotificationChannel(ch) // the user's own choices (sound, importance) are kept by Android
    }
}

class AndroidAlarms(private val ctx: Context) : AlarmPort {
    private val am: AlarmManager? = ctx.getSystemService(AlarmManager::class.java)

    private fun intent(id: Int) = Intent(ctx, ReminderReceiver::class.java)
        .setAction(AndroidReminders.ACTION_FIRE).putExtra(AndroidReminders.EXTRA_ID, id)

    override fun schedule(notificationId: Int, atEpochMs: Long): Boolean {
        val manager = am ?: return false
        val pi = PendingIntent.getBroadcast(ctx, notificationId, intent(notificationId),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        return if (exactAllowed()) {
            manager.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, atEpochMs, pi)
            true
        } else { // exact alarms not allowed (Android 12+ setting): Android may deliver it some minutes late
            manager.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, atEpochMs, pi)
            false
        }
    }

    override fun cancel(notificationId: Int) {
        val pi = PendingIntent.getBroadcast(ctx, notificationId, intent(notificationId),
            PendingIntent.FLAG_NO_CREATE or PendingIntent.FLAG_IMMUTABLE) ?: return
        am?.cancel(pi)
        pi.cancel()
    }

    override fun exactAllowed(): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.S || am?.canScheduleExactAlarms() == true
}

class AndroidNotifier(private val ctx: Context) : NotifierPort {
    private val nm: NotificationManager? = ctx.getSystemService(NotificationManager::class.java)

    override fun enabled(): Boolean {
        val manager = nm ?: return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return false
        if (!manager.areNotificationsEnabled()) return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = manager.getNotificationChannel(ReminderText.CHANNEL_ID)
            if (ch != null && ch.importance == NotificationManager.IMPORTANCE_NONE) return false
        }
        return true
    }

    override fun post(n: ReminderNotification) {
        val manager = nm ?: return
        AndroidReminders.ensureChannel(ctx)
        val open = Intent(ctx, MainActivity::class.java).setAction(AndroidReminders.ACTION_OPEN)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        n.sessionId?.let { open.putExtra(AndroidReminders.EXTRA_SESSION, it) }
        val tap = PendingIntent.getActivity(ctx, n.id, open,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val lines = n.text.split("\n")
        val b = builder()
            .setSmallIcon(smallIcon())
            .setContentTitle(n.title)
            .setContentText(lines.first())
            .setStyle(Notification.BigTextStyle().bigText(n.text))
            .setCategory(Notification.CATEGORY_REMINDER)
            .setAutoCancel(true)
            .setContentIntent(tap)
            .setOnlyAlertOnce(true)
        runCatching { manager.notify(n.id, b.build()) } // SecurityException if the permission was just revoked
    }

    /** res/drawable/ic_stat_reminder (white silhouette, as status-bar icons must be); the app icon otherwise. */
    @android.annotation.SuppressLint("DiscouragedApi") // looked up by name: no generated R class in the core
    private fun smallIcon(): Int =
        ctx.resources.getIdentifier("ic_stat_reminder", "drawable", ctx.packageName).takeIf { it != 0 }
            ?: ctx.applicationInfo.icon

    @Suppress("DEPRECATION") // Android 7.x has no channels: the priority is set on the notification
    private fun builder(): Notification.Builder =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) Notification.Builder(ctx, ReminderText.CHANNEL_ID)
        else Notification.Builder(ctx).setPriority(Notification.PRIORITY_HIGH)
            .setDefaults(Notification.DEFAULT_ALL)
}

/** A reminder alarm went off. */
class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != AndroidReminders.ACTION_FIRE) return
        val id = intent.getIntExtra(AndroidReminders.EXTRA_ID, -1)
        if (id < 0) return
        val pending = goAsync()
        AndroidReminders.background(pending) { AndroidReminders.engine(context).onAlarm(id) }
    }
}

/** Android forgets alarms on reboot; a clock or time-zone change moves them. Set them all again. */
class ReminderRescheduleReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action !in ACTIONS) return
        val pending = goAsync()
        AndroidReminders.background(pending) {
            AndroidReminders.ensureChannel(context)
            AndroidReminders.engine(context).rescheduleAll()
        }
    }

    companion object {
        val ACTIONS = setOf(Intent.ACTION_BOOT_COMPLETED, Intent.ACTION_MY_PACKAGE_REPLACED, Intent.ACTION_TIME_CHANGED,
            Intent.ACTION_TIMEZONE_CHANGED, "android.intent.action.QUICKBOOT_POWERON",
            AlarmManager.ACTION_SCHEDULE_EXACT_ALARM_PERMISSION_STATE_CHANGED)
    }
}
