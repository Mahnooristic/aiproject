package pk.edu.smarttimetable.reminders

import java.io.File
import java.net.URLDecoder
import java.net.URLEncoder
import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/*
 * Local lecture reminders (Phase 09): the Android-independent core.
 *
 * Plain Kotlin + java.time, so it runs (and is tested) on a plain JVM; the Android side (AlarmManager,
 * notification channel, receivers) is a thin adapter in AndroidReminders.kt.
 *
 * Rules:
 *  - ONE reminder per consolidated class, `lead` minutes (default 30) before it starts. A continuous two-slot
 *    lab is one class: one reminder. If raw back-to-back lab slots ever arrive, they are merged here too.
 *  - Class times are local to the university's time zone (Asia/Karachi), not the phone's: a reminder fires at
 *    the right instant even when the phone is set to another zone, and across daylight-saving changes.
 *  - Never for a class that has already started (missed while the phone was off: skipped, not sent late).
 *  - Each reminder has a stable key (from the server) and a unique notification id, persisted on the phone.
 *  - A sync replaces ONLY the given user's reminders; other users' records on the phone are never touched.
 *  - After a reboot (or a clock / time-zone change) every stored reminder is scheduled again.
 */

/** One class to be reminded of, as sent by the server plan (`GET /reminders/plan`). */
data class PlanItem(
    val key: String,
    val sessionId: String,
    val timetableId: String,
    val subject: String,
    val room: String?,
    val classType: String,
    val classDay: DayOfWeek,
    val classStart: LocalTime,
    val classEnd: LocalTime,
    val leadMinutes: Int,
    val zone: ZoneId,
) {
    val isLab: Boolean get() = classType == "laboratory"

    companion object {
        private val DAYS = DayOfWeek.values().associateBy { it.name.lowercase(Locale.ROOT) }

        /** Parses one plan item (the MethodChannel map); null when it is not a usable reminder. */
        fun fromMap(m: Map<*, *>): PlanItem? = runCatching {
            val lead = (m["lead_minutes"] as Number).toInt()
            require(lead in 1..120)
            val start = LocalTime.parse(m["class_start"] as String)
            val end = (m["class_end"] as? String)?.let(LocalTime::parse) ?: start
            PlanItem(
                key = (m["key"] as String).also { require(it.isNotBlank() && it.length <= 64) },
                sessionId = m["session_id"] as String,
                timetableId = m["timetable_id"] as String,
                subject = (m["subject"] as String).trim().also { require(it.isNotEmpty()) },
                room = (m["room"] as? String)?.trim()?.takeIf { it.isNotEmpty() },
                classType = m["class_type"] as? String ?: "lecture",
                classDay = DAYS.getValue((m["class_day"] as String).lowercase(Locale.ROOT)),
                classStart = start,
                classEnd = if (end.isBefore(start)) start else end,
                leadMinutes = lead,
                zone = ZoneId.of(m["timezone"] as String),
            )
        }.getOrNull()
    }
}

enum class ReminderState { SCHEDULED, BLOCKED }

/** A reminder as persisted on the phone. Epoch milliseconds are UTC instants. */
data class ReminderRecord(
    val userId: String,
    val notificationId: Int,
    val item: PlanItem,
    val state: ReminderState,
    val nextFireAt: Long?, // when the alarm is set for (null when not scheduled)
    val nextClassAt: Long?, // the class that alarm is for
    val lastNotifiedClassAt: Long?, // the class already announced (duplicate guard)
)

/** One weekly occurrence: when to remind, and when the class starts. */
data class Occurrence(val fireAt: Instant, val classAt: Instant)

data class ReminderNotification(
    val id: Int,
    val channelId: String,
    val title: String,
    val text: String,
    val userId: String?,
    val sessionId: String?,
)

/** Alarm scheduling (AlarmManager on Android). Setting an id again replaces its alarm. */
interface AlarmPort {
    /** Returns true when the alarm is exact (false: Android may deliver it a little late). */
    fun schedule(notificationId: Int, atEpochMs: Long): Boolean
    fun cancel(notificationId: Int)
    fun exactAllowed(): Boolean
}

/** Notification posting (NotificationManager on Android). */
interface NotifierPort {
    /** False when the user has denied notifications (Android 13+ permission) or turned the channel off. */
    fun enabled(): Boolean
    fun post(n: ReminderNotification)
}

data class SyncResult(
    val userId: String,
    val total: Int,
    val scheduled: Int, // new alarms
    val kept: Int, // unchanged reminders (alarm re-set at the same id)
    val cancelled: Int, // reminders of this user that are no longer in the plan
    val blocked: Int, // not scheduled because notifications are not allowed
    val mergedOrDuplicate: Int, // plan items dropped: duplicate key or second slot of a lab
    val invalid: Int, // plan items that could not be read
    val permission: Boolean,
    val exact: Boolean,
)

enum class AlarmOutcome {
    POSTED,
    DUPLICATE, // this class was already announced
    NOT_DUE, // delivered before its time (a stale or repeated alarm): nothing posted, alarm set again
    CLASS_STARTED, // delivered too late: the class has started, nothing posted
    PERMISSION_DENIED,
    UNKNOWN_REMINDER, // cancelled meanwhile
}

data class ReminderStatus(
    val userId: String,
    val total: Int,
    val scheduled: Int,
    val blocked: Int,
    val nextFireAt: Long?,
    val nextSubject: String?,
    val permission: Boolean,
    val exact: Boolean,
)

object ReminderText {
    const val CHANNEL_ID = "lecture_reminders"
    const val CHANNEL_NAME = "Lecture reminders"
    const val CHANNEL_DESCRIPTION = "A reminder 30 minutes before each lecture and lab in your timetable."
    const val TITLE = "Upcoming Lecture"
    const val TEST_ID = 1
    private val TIME = DateTimeFormatter.ofPattern("h:mm a", Locale.US)

    /**
     * "Your Artificial Intelligence lecture starts in 30 minutes." / "Room: CS-3 | Time: 11:30 AM".
     * The minutes are the real time left (normally the lead time; less if Android delivered the alarm late).
     */
    fun body(item: PlanItem, classAt: Instant, now: Instant): String {
        val left = maxOf(1L, (classAt.toEpochMilli() - now.toEpochMilli() + 59_999) / 60_000)
        val kind = when {
            item.isLab && item.subject.lowercase(Locale.ROOT).contains("lab") -> ""
            item.isLab -> " lab"
            else -> " lecture"
        }
        val minutes = if (left == 1L) "1 minute" else "$left minutes"
        val time = TIME.format(classAt.atZone(item.zone))
        return "Your ${item.subject}$kind starts in $minutes.\nRoom: ${item.room ?: "not printed"} | Time: $time"
    }

    fun test(lead: Int): ReminderNotification = ReminderNotification(
        TEST_ID, CHANNEL_ID, "Test notification",
        "Lecture reminders are working. You will get one $lead minutes before each class.", null, null)
}

object ReminderMath {
    /**
     * The next weekly occurrence whose reminder time is strictly after [now], in the class's time zone.
     * A class time that does not exist on a daylight-saving day is moved forward (java.time rule); "30 minutes
     * before" is 30 real minutes.
     */
    fun next(item: PlanItem, now: Instant): Occurrence {
        val today = now.atZone(item.zone).toLocalDate()
        for (i in 0L..14L) {
            val d = today.plusDays(i)
            if (d.dayOfWeek != item.classDay) continue
            val classAt = ZonedDateTime.of(d, item.classStart, item.zone).toInstant()
            val fireAt = classAt.minusSeconds(item.leadMinutes * 60L)
            if (fireAt.isAfter(now)) return Occurrence(fireAt, classAt)
        }
        error("no occurrence within two weeks") // unreachable: every weekday occurs twice in 15 days
    }

    /**
     * One reminder per class: drops duplicate keys and identical classes, and merges back-to-back slots of the
     * same lab on the same day (the second slot never gets its own reminder). Returns (kept, dropped count).
     */
    fun consolidate(items: List<PlanItem>): Pair<List<PlanItem>, Int> {
        val sorted = items.sortedWith(compareBy({ it.classDay }, { it.classStart }, { it.key }))
        val out = mutableListOf<PlanItem>()
        val keys = HashSet<String>()
        val same = HashSet<String>()
        for (it in sorted) {
            val identity = "${it.classDay}|${it.classStart}|${it.subject.lowercase(Locale.ROOT)}"
            if (!keys.add(it.key) || !same.add(identity)) continue
            val prev = out.lastOrNull()
            if (prev != null && it.isLab && prev.isLab && prev.classDay == it.classDay &&
                prev.subject.equals(it.subject, ignoreCase = true) && !it.classStart.isAfter(prev.classEnd)
            ) {
                out[out.lastIndex] = prev.copy(classEnd = maxOf(prev.classEnd, it.classEnd))
                continue
            }
            out.add(it)
        }
        return out to (items.size - out.size)
    }

    /** A unique, stable notification id: a hash of user + key, never the test id, probing past collisions. */
    fun allocateId(userId: String, key: String, used: Set<Int>): Int {
        var id = ("$userId|$key".hashCode() and 0x7fffffff).coerceAtLeast(2)
        while (id in used || id == ReminderText.TEST_ID) id = if (id == Int.MAX_VALUE) 2 else id + 1
        return id
    }
}

/** Reminder records persisted in one file (atomic replace). Unknown or damaged lines are dropped. */
class ReminderStore(private val file: File) {
    fun load(): List<ReminderRecord> {
        if (!file.exists()) return emptyList()
        val lines = runCatching { file.readLines(Charsets.UTF_8) }.getOrDefault(emptyList())
        if (lines.firstOrNull() != HEADER) return emptyList()
        return lines.drop(1).mapNotNull { decode(it) }
    }

    fun save(records: List<ReminderRecord>) {
        file.parentFile?.mkdirs()
        val tmp = File(file.parentFile, file.name + ".tmp")
        tmp.writeText((listOf(HEADER) + records.map(::encode)).joinToString("\n", postfix = "\n"), Charsets.UTF_8)
        if (!tmp.renameTo(file)) { // some file systems refuse to rename over an existing file
            file.delete()
            check(tmp.renameTo(file)) { "could not save reminders" }
        }
    }

    private fun enc(v: Any?): String = if (v == null) "~" else URLEncoder.encode(v.toString(), "UTF-8")
    private fun dec(v: String): String? = if (v == "~") null else URLDecoder.decode(v, "UTF-8")

    private fun encode(r: ReminderRecord): String = with(r.item) {
        listOf(r.userId, r.notificationId, key, sessionId, timetableId, subject, room, classType, classDay.name,
            classStart, classEnd, leadMinutes, zone.id, r.state.name, r.nextFireAt, r.nextClassAt,
            r.lastNotifiedClassAt).joinToString("\t") { enc(it) }
    }

    private fun decode(line: String): ReminderRecord? = runCatching {
        val f = line.split("\t").map(::dec)
        require(f.size == 17)
        val item = PlanItem(f[2]!!, f[3]!!, f[4]!!, f[5]!!, f[6], f[7]!!, DayOfWeek.valueOf(f[8]!!),
            LocalTime.parse(f[9]!!), LocalTime.parse(f[10]!!), f[11]!!.toInt(), ZoneId.of(f[12]!!))
        ReminderRecord(f[0]!!, f[1]!!.toInt(), item, ReminderState.valueOf(f[13]!!), f[14]?.toLong(),
            f[15]?.toLong(), f[16]?.toLong())
    }.getOrNull()

    companion object { const val HEADER = "smart-timetable-reminders v1" }
}

/**
 * The reminder engine. Every operation is serialised on one lock (the app, the alarm receiver and the boot
 * receiver may run at the same time) and saves the store before returning.
 */
class ReminderEngine(
    private val store: ReminderStore,
    private val alarms: AlarmPort,
    private val notifier: NotifierPort,
    private val clock: () -> Instant = Instant::now,
) {
    /** Replaces [userId]'s reminders with the plan: new ones scheduled, gone ones cancelled, others kept. */
    fun sync(userId: String, plan: List<Map<*, *>>, enabled: Boolean): SyncResult = synchronized(LOCK) {
        require(userId.isNotBlank())
        val parsed = plan.mapNotNull(PlanItem::fromMap)
        val (wanted, dropped) = if (enabled) ReminderMath.consolidate(parsed) else emptyList<PlanItem>() to 0
        val now = clock()
        val all = store.load()
        val others = all.filter { it.userId != userId }
        val mine = all.filter { it.userId == userId }.associateBy { it.item.key }
        val wantedKeys = wanted.map { it.key }.toSet()
        var cancelled = 0
        for (r in mine.values) if (r.item.key !in wantedKeys) { alarms.cancel(r.notificationId); cancelled++ }
        val used = others.map { it.notificationId }.toMutableSet()
        mine.values.filter { it.item.key in wantedKeys }.forEach { used.add(it.notificationId) }
        val permission = notifier.enabled()
        var scheduled = 0; var kept = 0; var blocked = 0
        val next = wanted.map { item ->
            val old = mine[item.key]
            val id = old?.notificationId ?: ReminderMath.allocateId(userId, item.key, used).also { used.add(it) }
            if (!permission) {
                alarms.cancel(id); blocked++
                ReminderRecord(userId, id, item, ReminderState.BLOCKED, null, null, old?.lastNotifiedClassAt)
            } else {
                val occ = ReminderMath.next(item, now)
                alarms.schedule(id, occ.fireAt.toEpochMilli())
                if (old != null && old.state == ReminderState.SCHEDULED) kept++ else scheduled++
                ReminderRecord(userId, id, item, ReminderState.SCHEDULED, occ.fireAt.toEpochMilli(),
                    occ.classAt.toEpochMilli(), old?.lastNotifiedClassAt)
            }
        }
        store.save(others + next)
        SyncResult(userId, next.size, scheduled, kept, cancelled, blocked, dropped, plan.size - parsed.size,
            permission, alarms.exactAllowed())
    }

    /** An alarm went off: post the reminder (once, and only if the class has not started), then set next week's. */
    fun onAlarm(notificationId: Int): AlarmOutcome = synchronized(LOCK) {
        val all = store.load().toMutableList()
        val i = all.indexOfFirst { it.notificationId == notificationId }
        if (i < 0) { alarms.cancel(notificationId); return AlarmOutcome.UNKNOWN_REMINDER } // cancelled meanwhile
        val r = all[i]
        val now = clock()
        val classAt = r.nextClassAt
        val fireAt = r.nextFireAt
        if (classAt == null || fireAt == null) return AlarmOutcome.UNKNOWN_REMINDER // blocked: no alarm was set
        if (now.toEpochMilli() < fireAt - EARLY_TOLERANCE_MS) {
            // delivered before its time (a stale or repeated alarm): keep this occurrence, set its alarm again
            all[i] = reschedule(r, Instant.ofEpochMilli(fireAt - 1))
            store.save(all)
            return AlarmOutcome.NOT_DUE
        }
        val outcome = when {
            r.lastNotifiedClassAt == classAt -> AlarmOutcome.DUPLICATE
            now.toEpochMilli() >= classAt -> AlarmOutcome.CLASS_STARTED
            !notifier.enabled() -> AlarmOutcome.PERMISSION_DENIED
            else -> {
                notifier.post(ReminderNotification(r.notificationId, ReminderText.CHANNEL_ID, ReminderText.TITLE,
                    ReminderText.body(r.item, Instant.ofEpochMilli(classAt), now), r.userId, r.item.sessionId))
                AlarmOutcome.POSTED
            }
        }
        val notified = if (outcome == AlarmOutcome.POSTED) classAt else r.lastNotifiedClassAt
        all[i] = reschedule(r.copy(lastNotifiedClassAt = notified), now) // the next weekly occurrence
        store.save(all)
        outcome
    }

    /** After a reboot, an app update or a clock / time-zone change: set every stored reminder again (all users;
     *  reminders whose time passed while the phone was off are skipped, the next one is set). */
    fun rescheduleAll(): Int = synchronized(LOCK) {
        val now = clock()
        val all = store.load().map { reschedule(it, now) }
        store.save(all)
        all.count { it.state == ReminderState.SCHEDULED }
    }

    /** Removes [userId]'s reminders (sign-out, account deleted). Other users' reminders stay. */
    fun cancelUser(userId: String): Int = synchronized(LOCK) {
        val all = store.load()
        val (mine, others) = all.partition { it.userId == userId }
        mine.forEach { alarms.cancel(it.notificationId) }
        store.save(others)
        mine.size
    }

    fun status(userId: String): ReminderStatus = synchronized(LOCK) {
        val mine = store.load().filter { it.userId == userId }
        val soonest = mine.filter { it.nextFireAt != null }.minByOrNull { it.nextFireAt!! }
        ReminderStatus(userId, mine.size, mine.count { it.state == ReminderState.SCHEDULED },
            mine.count { it.state == ReminderState.BLOCKED }, soonest?.nextFireAt, soonest?.item?.subject,
            notifier.enabled(), alarms.exactAllowed())
    }

    /** "Send test notification" (Settings). False when notifications are not allowed. */
    fun testNotification(lead: Int): Boolean {
        if (!notifier.enabled()) return false
        notifier.post(ReminderText.test(lead))
        return true
    }

    private fun reschedule(r: ReminderRecord, now: Instant): ReminderRecord {
        if (!notifier.enabled()) {
            alarms.cancel(r.notificationId)
            return r.copy(state = ReminderState.BLOCKED, nextFireAt = null, nextClassAt = null)
        }
        val occ = ReminderMath.next(r.item, now)
        alarms.schedule(r.notificationId, occ.fireAt.toEpochMilli())
        return r.copy(state = ReminderState.SCHEDULED, nextFireAt = occ.fireAt.toEpochMilli(),
            nextClassAt = occ.classAt.toEpochMilli())
    }

    companion object {
        private val LOCK = Any()
        const val EARLY_TOLERANCE_MS = 60_000L
    }
}
