package com.h4ndr3x.inkline

import com.h4ndr3x.inkline.protocol.Ack
import com.h4ndr3x.inkline.protocol.ActionState
import com.h4ndr3x.inkline.protocol.ActionStates
import com.h4ndr3x.inkline.protocol.Clear
import com.h4ndr3x.inkline.protocol.Colour
import com.h4ndr3x.inkline.protocol.Erase
import com.h4ndr3x.inkline.protocol.Ghost
import com.h4ndr3x.inkline.protocol.Hello
import com.h4ndr3x.inkline.protocol.Hover
import com.h4ndr3x.inkline.protocol.HoverExit
import com.h4ndr3x.inkline.protocol.Hud
import com.h4ndr3x.inkline.protocol.Message
import com.h4ndr3x.inkline.protocol.Mode
import com.h4ndr3x.inkline.protocol.PairConfirm
import com.h4ndr3x.inkline.protocol.PairNonce
import com.h4ndr3x.inkline.protocol.PairResult
import com.h4ndr3x.inkline.protocol.PairReveal
import com.h4ndr3x.inkline.protocol.PairStart
import com.h4ndr3x.inkline.protocol.Ping
import com.h4ndr3x.inkline.protocol.Pong
import com.h4ndr3x.inkline.protocol.Redo
import com.h4ndr3x.inkline.protocol.Refused
import com.h4ndr3x.inkline.protocol.Sample
import com.h4ndr3x.inkline.protocol.Samples
import com.h4ndr3x.inkline.protocol.SavePng
import com.h4ndr3x.inkline.protocol.SaveStep
import com.h4ndr3x.inkline.protocol.SetMode
import com.h4ndr3x.inkline.protocol.ShowOverlay
import com.h4ndr3x.inkline.protocol.State
import com.h4ndr3x.inkline.protocol.Stats
import com.h4ndr3x.inkline.protocol.StrokeBegin
import com.h4ndr3x.inkline.protocol.StrokeEnd
import com.h4ndr3x.inkline.protocol.Target
import com.h4ndr3x.inkline.protocol.ToolState
import com.h4ndr3x.inkline.protocol.Undo
import com.h4ndr3x.inkline.protocol.Welcome
import java.io.File

/** Reads the golden files in `fixtures/`, whose format is in PROTOCOL.md 8. */
object Golden {
    private val root = File(System.getProperty("inkline.fixtures") ?: error("inkline.fixtures is not set"))

    /** Fails if there are none, so that a moved folder can't pass as no work. */
    fun files(folder: String): List<File> = File(root, folder)
        .listFiles { file -> file.extension == "json" }
        .orEmpty()
        .sorted()
        .ifEmpty { error("no golden files in ${File(root, folder)}") }

    /** `folder/name` for each file. `verify.py` looks for these names in the results. */
    fun names(folder: String): List<String> = files(folder).map { "$folder/${it.nameWithoutExtension}" }

    fun file(path: String) = File(root, path)

    fun load(file: File): Any? = Json(file.readText()).read()

    fun message(note: JsonObject): Message {
        val f = note.child("fields")
        return when (val name = note["message"]) {
            "STROKE_BEGIN" -> strokeBegin(f)
            "SAMPLES" -> Samples(f.long("seq"), f.id("stroke_id"), f.int("flags"), f.rows("samples").map(::sample))
            "STROKE_END" -> StrokeEnd(f.long("seq"), f.id("stroke_id"), f.long("sample_count"), f.time("t_ns"))
            "HOVER" -> Hover(f.time("t_ns"), f.float("x"), f.float("y"), f.int("flags"))
            "HOVER_EXIT" -> HoverExit(f.time("t_ns"))
            "ERASE" -> Erase(f.long("seq"), f.id("action_id"), f.ids("stroke_ids"))
            "CLEAR" -> Clear(f.long("seq"), f.id("action_id"), f.ids("stroke_ids"))
            "UNDO" -> Undo(f.long("seq"), f.id("action_id"), f.long("revision"))
            "REDO" -> Redo(f.long("seq"), f.id("action_id"), f.long("revision"))
            "ACTION_STATES" -> ActionStates(f.states("states"))
            "TOOL_STATE" -> ToolState(f.int("size"), f.colour("colour"))
            "GHOST" -> Ghost(f.flag("on"))
            "MODE" -> SetMode(Mode.entries[f.int("mode")])
            "OVERLAY" -> ShowOverlay(f.flag("shown"))
            "SAVE_PNG" -> SavePng(SaveStep.entries[f.int("step")])
            "HUD" -> Hud(f.flag("on"))
            "TARGET" -> Target(f.float("aspect"))
            "STATE" -> State(
                mode = Mode.entries[f.int("mode")],
                overlayShown = f.flag("overlay_shown"),
                ghost = f.flag("ghost"),
                hud = f.flag("hud"),
                ghostSeconds = f.float("ghost_seconds"),
                maxWidths = listOf("small", "medium", "large").map { f.float("max_width_$it") },
                minWidthRatio = f.float("min_width_ratio"),
                pressureCurve = f.float("pressure_curve"),
                minCutoffHz = f.float("min_cutoff_hz"),
                beta = f.float("beta"),
                dCutoffHz = f.float("d_cutoff_hz"),
            )
            "HELLO" ->
                Hello(f.int("version"), f.text("phone_id"), f.text("token"), f.id("drawing_id"), f.text("name"))
            "WELCOME" -> Welcome(f.int("version"), f.flag("known"), f.long("last_seq"), f.text("name"))
            "REFUSED" -> Refused(f.int("reason"), f.int("version"))
            "ACK" -> Ack(f.long("seq"))
            "PING" -> Ping(f.long("ping_id"), f.time("sent_ns"))
            "PONG" -> Pong(f.long("ping_id"), f.time("sent_ns"), f.time("received_ns"), f.time("answered_ns"))
            "STATS" -> Stats(
                count = f.long("count"),
                requestP50 = f.float("request_p50"),
                requestP95 = f.float("request_p95"),
                paintP50 = f.float("paint_p50"),
                paintP95 = f.float("paint_p95"),
                clockError = f.float("clock_error"),
            )
            "PAIR_START" -> PairStart(f.int("version"), f.text("phone_id"), f.text("commit"), f.text("name"))
            "PAIR_NONCE" -> PairNonce(f.text("nonce"))
            "PAIR_REVEAL" -> PairReveal(f.text("nonce"))
            "PAIR_CONFIRM" -> PairConfirm
            "PAIR_RESULT" -> PairResult(f.text("token"), f.text("name"))
            else -> error("Golden.kt can't build a $name message yet")
        }
    }

    fun strokeBegin(f: JsonObject) = StrokeBegin(
        seq = f.long("seq"),
        strokeId = f.id("stroke_id"),
        flags = f.int("flags"),
        colour = f.colour("colour"),
        minWidth = f.float("min_width"),
        maxWidth = f.float("max_width"),
        pressureCurve = f.float("pressure_curve"),
        minCutoffHz = f.float("min_cutoff_hz"),
        beta = f.float("beta"),
        dCutoffHz = f.float("d_cutoff_hz"),
    )

    fun sample(row: List<Any?>): Sample {
        val numbers = row.drop(1).map { (it as Double).toFloat() }
        return Sample(
            (row[0] as String).toLong(),
            numbers[0], numbers[1], numbers[2], numbers[3], numbers[4], numbers[5].toInt(),
        )
    }
}

typealias JsonObject = Map<String, Any?>

@Suppress("UNCHECKED_CAST")
fun Any?.asObject() = this as JsonObject

@Suppress("UNCHECKED_CAST")
fun Any?.asList() = this as List<Any?>

fun JsonObject.child(name: String) = getValue(name).asObject()
fun JsonObject.rows(name: String) = getValue(name).asList().map { it.asList() }
fun JsonObject.numbers(name: String) = getValue(name).asList().map { it as Double }
fun JsonObject.ids(name: String) = getValue(name).asList().map { hexId(it as String) }
fun JsonObject.id(name: String) = hexId(getValue(name) as String)
fun JsonObject.time(name: String) = (getValue(name) as String).toLong()
fun JsonObject.float(name: String) = (getValue(name) as Double).toFloat()
fun JsonObject.flag(name: String) = getValue(name) as Boolean
fun JsonObject.text(name: String) = getValue(name) as String
fun JsonObject.colour(name: String) =
    numbers(name).map(Double::toInt).let { (r, g, b, a) -> Colour(r, g, b, a) }
fun JsonObject.states(name: String) = rows(name).map { (id, revision, undone) ->
    ActionState(hexId(id as String), (revision as Double).toLong(), undone as Boolean)
}
fun JsonObject.long(name: String) = (getValue(name) as Double).toLong()
fun JsonObject.int(name: String) = (getValue(name) as Double).toInt()

private fun hexId(text: String) = text.removePrefix("0x").toULong(16).toLong()

/**
 * Enough JSON for the golden files. Android's own `org.json` is an empty shell in
 * unit tests, and a library would be one more fixed version to look after.
 */
private class Json(private val text: String) {
    private var at = 0

    fun read(): Any? = value().also {
        skipSpace()
        require(at == text.length) { "text after the end at $at" }
    }

    private fun value(): Any? {
        skipSpace()
        return when (text[at]) {
            '{' -> buildMap {
                items('}') {
                    val name = string()
                    skipSpace()
                    expect(':')
                    put(name, value())
                }
            }
            '[' -> buildList { items(']') { add(value()) } }
            '"' -> string()
            else -> {
                val word = text.substring(at).takeWhile { it !in ",]} \r\n\t" }
                at += word.length
                when (word) {
                    "null" -> null
                    "true" -> true
                    "false" -> false
                    else -> word.toDouble()
                }
            }
        }
    }

    private inline fun items(close: Char, item: () -> Unit) {
        at++
        skipSpace()
        while (text[at] != close) {
            item()
            skipSpace()
            if (text[at] == ',') at++ else require(text[at] == close) { "unexpected '${text[at]}' at $at" }
            skipSpace()
        }
        at++
    }

    private fun string(): String {
        expect('"')
        val end = text.indexOf('"', at)
        val raw = text.substring(at, end)
        at = end + 1
        return UNICODE.replace(raw) { it.groupValues[1].toInt(16).toChar().toString() }
            .also { require('\\' !in it) { "this escape is not supported" } }
    }

    private fun expect(char: Char) = require(text[at++] == char) { "'$char' expected at ${at - 1}" }

    private fun skipSpace() {
        while (at < text.length && text[at].isWhitespace()) at++
    }

    private companion object {
        val UNICODE = Regex("""\\u(....)""")
    }
}
