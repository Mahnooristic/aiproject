package pk.edu.smarttimetable.reminders

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime
import java.util.TimeZone

/** In-memory stand-ins for AlarmManager / NotificationManager (unit tests only). */
class FakeAlarms(var exact: Boolean = true) : AlarmPort {
    val set = LinkedHashMap<Int, Long>()
    val cancelled = mutableListOf<Int>()
    override fun schedule(notificationId: Int, atEpochMs: Long): Boolean { set[notificationId] = atEpochMs; return exact }
    override fun cancel(notificationId: Int) { set.remove(notificationId); cancelled.add(notificationId) }
    override fun exactAllowed() = exact
}

class FakeNotifier(var allowed: Boolean = true) : NotifierPort {
    val posted = mutableListOf<ReminderNotification>()
    override fun enabled() = allowed
    override fun post(n: ReminderNotification) { posted.add(n) }
}

class ReminderCoreTest {
    private val khi = ZoneId.of("Asia/Karachi")
    private lateinit var dir: File
    private lateinit var store: ReminderStore
    private lateinit var alarms: FakeAlarms
    private lateinit var notifier: FakeNotifier
    private var now: Instant = at("2026-12-14T08:00") // Monday 08:00 in Karachi
    private lateinit var engine: ReminderEngine
    private val defaultZone = TimeZone.getDefault()

    private fun at(local: String, zone: ZoneId = khi): Instant = ZonedDateTime.of(
        java.time.LocalDateTime.parse(local), zone).toInstant()

    private fun item(key: String, day: String, start: String, end: String, subject: String, room: String? = "CS-3",
                     type: String = "lecture", lead: Int = 30, tz: String = "Asia/Karachi") = mapOf(
        "key" to key, "session_id" to "s-$key", "timetable_id" to "t1", "subject" to subject, "room" to room,
        "class_type" to type, "class_day" to day, "class_start" to start, "class_end" to end, "lead_minutes" to lead,
        "timezone" to tz)

    // BCS-FA25-3B in the real V-4 timetable (Monday lab 10:00-13:00 = two slots, consolidated)
    private val week = listOf(
        item("lab", "Monday", "10:00", "13:00", "Database Systems-Lab", "CS LAB-2", "laboratory"),
        item("se", "Monday", "13:30", "15:00", "Software Engineering", "CS-3"),
        item("db", "Tuesday", "10:00", "11:30", "Database Systems", "CS-2"),
        item("dsl", "Tuesday", "13:30", "16:30", "Data Structures-Lab", "CS LAB-2", "laboratory"))

    @Before fun setUp() {
        dir = Files.createTempDirectory("reminders").toFile()
        store = ReminderStore(File(dir, "reminders.txt"))
        alarms = FakeAlarms(); notifier = FakeNotifier()
        engine = ReminderEngine(store, alarms, notifier) { now }
    }

    @After fun tearDown() { dir.deleteRecursively(); TimeZone.setDefault(defaultZone) }

    private fun recordOf(user: String, key: String) = store.load().single { it.userId == user && it.item.key == key }

    // ---------------------------------------------------------------- timing and message

    @Test fun lectureReminderIs30MinutesBeforeWithTheExactMessage() {
        engine.sync("u1", listOf(item("ai", "Tuesday", "11:30", "13:00", "Artificial Intelligence", "CS-3")), true)
        val r = recordOf("u1", "ai")
        assertEquals(at("2026-12-15T11:00").toEpochMilli(), alarms.set[r.notificationId]) // 11:00 for 11:30
        now = at("2026-12-15T11:00")
        assertEquals(AlarmOutcome.POSTED, engine.onAlarm(r.notificationId))
        val n = notifier.posted.single()
        assertEquals("Upcoming Lecture", n.title)
        assertEquals("Your Artificial Intelligence lecture starts in 30 minutes.\nRoom: CS-3 | Time: 11:30 AM", n.text)
        assertEquals(ReminderText.CHANNEL_ID, n.channelId)
        assertEquals("s-ai", n.sessionId)
        // next week's reminder is set right away
        assertEquals(at("2026-12-22T11:00").toEpochMilli(), alarms.set[r.notificationId])
    }

    @Test fun twoSlotLabGetsExactlyOneReminder() {
        engine.sync("u1", week, true)
        val lab = recordOf("u1", "lab")
        assertEquals(at("2026-12-14T09:30").toEpochMilli(), alarms.set[lab.notificationId])
        val elevenOClock = at("2026-12-14T11:00").toEpochMilli()
        assertFalse(alarms.set.containsValue(elevenOClock)) // never a second reminder for the second slot
        now = at("2026-12-14T09:30")
        engine.onAlarm(lab.notificationId)
        assertEquals("Your Database Systems-Lab starts in 30 minutes.\nRoom: CS LAB-2 | Time: 10:00 AM",
            notifier.posted.single().text)
    }

    @Test fun rawBackToBackLabSlotsAreMergedIntoOneReminder() {
        val raw = listOf(item("slot1", "Monday", "10:00", "11:30", "Database Systems-Lab", "CS LAB-2", "laboratory"),
            item("slot2", "Monday", "11:30", "13:00", "Database Systems-Lab", "CS LAB-2", "laboratory"),
            item("lec1", "Monday", "13:30", "15:00", "Software Engineering"),
            item("lec2", "Monday", "15:00", "16:30", "Software Engineering")) // two lectures stay two
        val res = engine.sync("u1", raw, true)
        assertEquals(3, res.total); assertEquals(1, res.mergedOrDuplicate)
        assertEquals(setOf("slot1", "lec1", "lec2"), store.load().map { it.item.key }.toSet())
        assertEquals("13:00", recordOf("u1", "slot1").item.classEnd.toString())
        assertFalse(alarms.set.containsValue(at("2026-12-14T11:00").toEpochMilli()))
    }

    @Test fun labWithoutLabInItsNameSaysLab() {
        val i = PlanItem.fromMap(item("x", "Friday", "10:00", "13:00", "Digital Logic Design", "DLD Lab", "laboratory"))!!
        assertTrue(ReminderText.body(i, at("2026-12-18T10:00"), at("2026-12-18T09:30"))
            .startsWith("Your Digital Logic Design lab starts in 30 minutes."))
        val noRoom = PlanItem.fromMap(item("y", "Friday", "14:00", "15:30", "Calculus", null))!!
        assertTrue(ReminderText.body(noRoom, at("2026-12-18T14:00"), at("2026-12-18T13:30"))
            .endsWith("Room: not printed | Time: 2:00 PM"))
    }

    // ---------------------------------------------------------------- duplicates and ids

    @Test fun syncingTheSamePlanTwiceCreatesNoDuplicates() {
        val first = engine.sync("u1", week, true)
        val ids = store.load().associate { it.item.key to it.notificationId }
        val second = engine.sync("u1", week + week.first(), true) // a duplicate item in the plan too
        assertEquals(4, first.scheduled); assertEquals(0, second.scheduled); assertEquals(4, second.kept)
        assertEquals(1, second.mergedOrDuplicate)
        assertEquals(ids, store.load().associate { it.item.key to it.notificationId }) // same ids
        assertEquals(4, alarms.set.size); assertEquals(4, store.load().size)
    }

    @Test fun aRepeatedOrStaleAlarmNeverPostsTwice() {
        engine.sync("u1", week, true)
        val lab = recordOf("u1", "lab")
        now = at("2026-12-14T09:30")
        assertEquals(AlarmOutcome.POSTED, engine.onAlarm(lab.notificationId))
        now = at("2026-12-14T09:30:30")
        assertEquals(AlarmOutcome.NOT_DUE, engine.onAlarm(lab.notificationId)) // the same alarm again
        assertEquals(1, notifier.posted.size)
        assertEquals(at("2026-12-21T09:30").toEpochMilli(), alarms.set[lab.notificationId])
    }

    @Test fun notificationIdsAreUniqueStableAndNeverTheTestId() {
        val many = (0 until 300).map { item("k$it", "Wednesday", "08:30", "10:00", "Course $it") }
        engine.sync("u1", many, true)
        engine.sync("u2", many, true)
        val ids = store.load().map { it.notificationId }
        assertEquals(600, ids.toSet().size)
        assertFalse(ids.contains(ReminderText.TEST_ID))
        val h = ("u|k".hashCode() and 0x7fffffff).coerceAtLeast(2)
        assertEquals(h + 1, ReminderMath.allocateId("u", "k", setOf(h)))
    }

    // ---------------------------------------------------------------- replacement and isolation

    @Test fun replacingOneUsersTimetableOnlyChangesThatUsersReminders() {
        engine.sync("alice", week, true)
        engine.sync("bob", listOf(item("b1", "Friday", "08:30", "10:00", "Calculus")), true)
        val bob = store.load().filter { it.userId == "bob" }
        val bobAlarm = alarms.set[bob.single().notificationId]
        val aliceIds = store.load().filter { it.userId == "alice" }.associate { it.item.key to it.notificationId }
        val v2 = week.filter { it["key"] != "se" } + item("ai", "Wednesday", "11:30", "13:00", "Artificial Intelligence")
        val res = engine.sync("alice", v2, true)
        assertEquals(1, res.cancelled); assertEquals(1, res.scheduled); assertEquals(3, res.kept)
        assertTrue(alarms.cancelled.contains(aliceIds.getValue("se"))) // old reminder cancelled
        assertFalse(alarms.set.containsKey(aliceIds.getValue("se")))
        assertEquals(at("2026-12-16T11:00").toEpochMilli(), alarms.set[recordOf("alice", "ai").notificationId])
        assertEquals(aliceIds.getValue("lab"), recordOf("alice", "lab").notificationId) // unchanged class kept
        assertEquals(bob, store.load().filter { it.userId == "bob" }) // bob untouched
        assertEquals(bobAlarm, alarms.set[bob.single().notificationId])
        assertFalse(alarms.cancelled.contains(bob.single().notificationId))
        // signing alice out removes only hers
        assertEquals(4, engine.cancelUser("alice"))
        assertEquals(listOf("bob"), store.load().map { it.userId }.distinct())
        assertEquals(1, alarms.set.size)
    }

    @Test fun switchingRemindersOffCancelsOnlyThatUser() {
        engine.sync("alice", week, true)
        engine.sync("bob", week, true)
        val res = engine.sync("alice", week, false)
        assertEquals(4, res.cancelled); assertEquals(0, res.total)
        assertEquals(4, alarms.set.size)
        assertTrue(store.load().all { it.userId == "bob" })
    }

    // ---------------------------------------------------------------- permission denied

    @Test fun permissionDeniedSchedulesNothingAndRecoversWhenGranted() {
        notifier.allowed = false
        val res = engine.sync("u1", week, true)
        assertFalse(res.permission); assertEquals(4, res.blocked); assertEquals(0, res.scheduled)
        assertTrue(alarms.set.isEmpty())
        assertTrue(store.load().all { it.state == ReminderState.BLOCKED && it.nextFireAt == null })
        assertFalse(engine.testNotification(30))
        assertEquals(4, engine.status("u1").blocked)
        notifier.allowed = true // the user allows notifications in Settings
        assertEquals(4, engine.rescheduleAll())
        assertEquals(4, alarms.set.size)
        assertTrue(engine.testNotification(30))
        assertEquals("Test notification", notifier.posted.single().title)
        // denied again before an alarm goes off: nothing is posted
        val lab = recordOf("u1", "lab")
        notifier.allowed = false; now = at("2026-12-14T09:30")
        assertEquals(AlarmOutcome.PERMISSION_DENIED, engine.onAlarm(lab.notificationId))
        assertEquals(1, notifier.posted.size)
    }

    // ---------------------------------------------------------------- reboot

    @Test fun rebootReschedulesEverythingAndSkipsWhatWasMissed() {
        engine.sync("alice", week, true)
        engine.sync("bob", listOf(item("b1", "Monday", "15:00", "16:30", "Calculus")), true)
        // the phone is off from 09:00 to 10:15 on Monday: the 09:30 lab reminder was missed
        val booted = FakeAlarms() // Android forgets every alarm on reboot
        now = at("2026-12-14T10:15")
        val afterBoot = ReminderEngine(ReminderStore(File(dir, "reminders.txt")), booted, notifier) { now }
        assertEquals(5, afterBoot.rescheduleAll())
        assertEquals(5, booted.set.size)
        val lab = recordOf("alice", "lab")
        assertEquals(at("2026-12-21T09:30").toEpochMilli(), booted.set[lab.notificationId]) // next week, not late
        assertEquals(at("2026-12-14T13:00").toEpochMilli(), booted.set[recordOf("alice", "se").notificationId])
        assertEquals(at("2026-12-14T14:30").toEpochMilli(), booted.set[recordOf("bob", "b1").notificationId])
        assertTrue(notifier.posted.isEmpty())
        assertTrue(booted.set.values.all { it > now.toEpochMilli() })
    }

    @Test fun storeSurvivesRoundTripAndIgnoresDamage() {
        engine.sync("u1", listOf(item("t", "Monday", "08:30", "10:00", "Tab\tand\nnewline & %", null)), true)
        val loaded = ReminderStore(File(dir, "reminders.txt")).load().single()
        assertEquals("Tab\tand\nnewline & %", loaded.item.subject); assertNull(loaded.item.room)
        File(dir, "reminders.txt").appendText("garbage line\n")
        assertEquals(1, ReminderStore(File(dir, "reminders.txt")).load().size)
        File(dir, "reminders.txt").writeText("not a reminder file")
        assertTrue(ReminderStore(File(dir, "reminders.txt")).load().isEmpty())
    }

    // ---------------------------------------------------------------- time zones and past classes

    @Test fun universityTimeZoneDecidesNotThePhones() {
        TimeZone.setDefault(TimeZone.getTimeZone("America/Los_Angeles"))
        engine.sync("u1", week, true)
        assertEquals(Instant.parse("2026-12-14T04:30:00Z").toEpochMilli(), alarms.set[recordOf("u1", "lab").notificationId])
        now = Instant.parse("2026-12-14T04:30:00Z")
        engine.onAlarm(recordOf("u1", "lab").notificationId)
        assertTrue(notifier.posted.single().text.endsWith("Time: 10:00 AM")) // Karachi time, not 8:30 PM
    }

    @Test fun daylightSavingAndMidnightAreHandled() {
        val london = ZoneId.of("Europe/London")
        // 2027-03-28 01:00 GMT the clocks go forward: 01:30 does not exist, java.time moves it to 02:30 BST
        val gap = PlanItem.fromMap(item("g", "Sunday", "01:30", "02:30", "Night class", tz = "Europe/London"))!!
        val occ = ReminderMath.next(gap, at("2027-03-27T12:00", london))
        assertEquals(Instant.parse("2027-03-28T01:30:00Z"), occ.classAt)
        assertEquals(Instant.parse("2027-03-28T01:00:00Z"), occ.fireAt) // 30 real minutes before
        val summer = PlanItem.fromMap(item("s", "Monday", "09:00", "10:30", "Morning", tz = "Europe/London"))!!
        assertEquals(Instant.parse("2027-03-29T07:30:00Z"), ReminderMath.next(summer, at("2027-03-27T12:00", london)).fireAt)
        val early = PlanItem.fromMap(item("e", "Tuesday", "00:15", "01:00", "Early", lead = 30))!!
        assertEquals(at("2026-12-14T23:45"), ReminderMath.next(early, now).fireAt) // the evening before
    }

    @Test fun pastClassesAreNeverRemindedOrScheduled() {
        now = at("2026-12-14T09:45") // after the lab's 09:30 reminder, before the lab
        engine.sync("u1", week, true)
        val lab = recordOf("u1", "lab")
        assertEquals(at("2026-12-21T09:30").toEpochMilli(), alarms.set[lab.notificationId]) // next week
        assertTrue(alarms.set.values.all { it > now.toEpochMilli() })
        // an alarm delivered late, after the class started: nothing is posted
        engine.sync("u2", listOf(item("x", "Monday", "13:30", "15:00", "Software Engineering")), true)
        val x = recordOf("u2", "x")
        now = at("2026-12-14T13:40")
        assertEquals(AlarmOutcome.CLASS_STARTED, engine.onAlarm(x.notificationId))
        assertTrue(notifier.posted.isEmpty())
        assertEquals(at("2026-12-21T13:00").toEpochMilli(), alarms.set[x.notificationId])
    }

    @Test fun aLateButStillUsefulReminderSaysTheRealTimeLeft() {
        engine.sync("u1", week, true)
        now = at("2026-12-14T09:50") // Doze delayed the 09:30 alarm
        assertEquals(AlarmOutcome.POSTED, engine.onAlarm(recordOf("u1", "lab").notificationId))
        assertTrue(notifier.posted.single().text.startsWith("Your Database Systems-Lab starts in 10 minutes."))
    }

    @Test fun cancelledReminderAlarmIsIgnored() {
        engine.sync("u1", week, true)
        val id = recordOf("u1", "se").notificationId
        engine.sync("u1", week.filter { it["key"] != "se" }, true)
        now = at("2026-12-14T13:00")
        assertEquals(AlarmOutcome.UNKNOWN_REMINDER, engine.onAlarm(id))
        assertTrue(notifier.posted.isEmpty())
    }

    @Test fun invalidPlanItemsAreSkippedAndCounted() {
        val bad = listOf(item("a", "Funday", "10:00", "11:00", "X"), item("b", "Monday", "25:00", "11:00", "X"),
            item("c", "Monday", "10:00", "11:00", "X", lead = 0), mapOf("key" to "d"),
            item("e", "Monday", "10:00", "11:00", "X", tz = "Mars/Base"))
        val res = engine.sync("u1", bad + week, true)
        assertEquals(5, res.invalid); assertEquals(4, res.total)
        assertNotEquals(0, alarms.set.size)
    }
}
