package pk.edu.smarttimetable.e2e

import pk.edu.smarttimetable.reminders.AlarmPort
import pk.edu.smarttimetable.reminders.NotifierPort
import pk.edu.smarttimetable.reminders.ReminderEngine
import pk.edu.smarttimetable.reminders.ReminderNotification
import pk.edu.smarttimetable.reminders.ReminderStore
import pk.edu.smarttimetable.share.ContentSource
import pk.edu.smarttimetable.share.Origin
import pk.edu.smarttimetable.share.PendingShareStore
import pk.edu.smarttimetable.share.ShareImporter
import java.io.File
import java.io.InputStream
import java.net.URLDecoder
import java.time.Instant
import kotlin.system.exitProcess

/*
 * Phase 10 end-to-end harness (test code, never shipped): runs the REAL share importer and the REAL reminder
 * engine on a plain JVM so the Python end-to-end tests can chain them with the real backend:
 *
 *   WhatsApp share -> ShareImporter (private copy) -> upload -> validate -> extract -> match -> confirm
 *   -> GET /reminders/plan -> ReminderEngine.sync -> alarms -> alarm fires -> notification text -> reboot.
 *
 * Only Android's own services are stood in for: the WhatsApp content provider (a file), AlarmManager (alarms
 * are printed and kept in <state>.alarms, like the OS keeps them until a reboot) and NotificationManager
 * (notifications are printed). The reminder records are the engine's real store file.
 *
 *   share  <dir> <file>...                         -> ACCEPTED/REJECTED lines
 *   sync   <state> <user> <plan-file> <now-ms> [denied]
 *   fire   <state> <id> <now-ms> [denied]          -> OUTCOME + NOTIFY lines
 *   reboot <state> <now-ms>                        -> alarms forgotten, then rescheduleAll
 *   cancel <state> <user>
 * Plan file: one reminder per line, URL-encoded key=value pairs (as `GET /reminders/plan` items).
 */

private class FileSource(private val f: File) : ContentSource {
    override val scheme = "content"
    override val authority = "com.whatsapp.provider.media" // what WhatsApp hands to "Share with"
    override val declaredMime: String? = when (f.extension.lowercase()) {
        "pdf" -> "application/pdf"
        "xlsx" -> "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        "xls" -> "application/vnd.ms-excel"
        "csv" -> "text/comma-separated-values" // WhatsApp's CSV type
        "jpg", "jpeg" -> "image/jpeg"
        "png" -> "image/png"
        else -> "application/octet-stream"
    }
    override fun displayName(): String = f.name
    override fun declaredSize(): Long = f.length()
    override fun open(): InputStream = f.inputStream()
}

/** AlarmManager stand-in: alarms survive between commands (like the OS) until `reboot` clears them. */
private class StateAlarms(private val file: File) : AlarmPort {
    val set: MutableMap<Int, Long> = if (file.exists()) file.readLines().filter { it.isNotBlank() }
        .associate { it.split("\t").let { p -> p[0].toInt() to p[1].toLong() } }.toMutableMap() else mutableMapOf()
    override fun schedule(notificationId: Int, atEpochMs: Long): Boolean { set[notificationId] = atEpochMs; save(); return true }
    override fun cancel(notificationId: Int) { if (set.remove(notificationId) != null) println("CANCEL\t$notificationId"); save() }
    override fun exactAllowed() = true
    fun save() = file.writeText(set.entries.joinToString("") { "${it.key}\t${it.value}\n" })
}

private class PrintingNotifier(private val allowed: Boolean) : NotifierPort {
    override fun enabled() = allowed
    override fun post(n: ReminderNotification) =
        println("NOTIFY\t${n.id}\t${n.channelId}\t${n.title}\t${n.text.replace("\n", "\\n")}\t${n.sessionId}")
}

private fun engine(state: String, now: Long, denied: Boolean): Pair<ReminderEngine, StateAlarms> {
    val alarms = StateAlarms(File("$state.alarms"))
    return ReminderEngine(ReminderStore(File("$state.records")), alarms, PrintingNotifier(!denied)) {
        Instant.ofEpochMilli(now)
    } to alarms
}

private fun printAlarms(state: String, alarms: StateAlarms) {
    val records = ReminderStore(File("$state.records")).load().associateBy { it.notificationId }
    for ((id, at) in alarms.set.entries.sortedBy { it.value }) {
        val r = records[id]
        println("ALARM\t$id\t$at\t${r?.userId}\t${r?.item?.key}\t${r?.item?.subject}\t${r?.item?.classStart}")
    }
}

private fun readPlan(f: File): List<Map<String, Any?>> = f.readLines().filter { it.isNotBlank() }.map { line ->
    line.split("&").associate { kv ->
        val (k, v) = kv.split("=", limit = 2).map { URLDecoder.decode(it, "UTF-8") }
        k to (if (k == "lead_minutes") v.toInt() else if (v == "") null else v)
    }
}

fun main(args: Array<String>) {
    when (args.firstOrNull()) {
        "share" -> {
            val store = PendingShareStore(File(args[1]))
            val r = ShareImporter("pk.edu.smarttimetable", store)
                .importBatch(args.drop(2).map { FileSource(File(it)) }, Origin.SHARE, "com.whatsapp")
            r.accepted.forEach { println("ACCEPTED\t${it.path}\t${it.displayName}\t${it.kind}\t${it.sha256}\t${it.sourceApp}") }
            r.rejected.forEach { println("REJECTED\t${it.code}\t${it.displayName}\t${it.userMessage}") }
        }
        "sync" -> {
            val (e, alarms) = engine(args[1], args[4].toLong(), args.getOrNull(5) == "denied")
            val res = e.sync(args[2], readPlan(File(args[3])), true)
            println("SYNC\t${res.total}\t${res.scheduled}\t${res.kept}\t${res.cancelled}\t${res.blocked}\t${res.mergedOrDuplicate}\t${res.invalid}")
            printAlarms(args[1], alarms)
        }
        "fire" -> {
            val (e, alarms) = engine(args[1], args[3].toLong(), args.getOrNull(4) == "denied")
            println("OUTCOME\t${e.onAlarm(args[2].toInt())}")
            printAlarms(args[1], alarms)
        }
        "reboot" -> {
            File("${args[1]}.alarms").delete() // Android forgets every alarm on reboot
            val (e, alarms) = engine(args[1], args[2].toLong(), false)
            println("RESCHEDULED\t${e.rescheduleAll()}")
            printAlarms(args[1], alarms)
        }
        "cancel" -> {
            val (e, alarms) = engine(args[1], System.currentTimeMillis(), false)
            println("CANCELLED\t${e.cancelUser(args[2])}")
            printAlarms(args[1], alarms)
        }
        else -> { System.err.println("usage: share|sync|fire|reboot|cancel ..."); exitProcess(2) }
    }
}
