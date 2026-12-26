package com.h4ndr3x.inkline.net

import com.h4ndr3x.inkline.Config
import com.h4ndr3x.inkline.ink.Brush
import com.h4ndr3x.inkline.ink.InkController
import com.h4ndr3x.inkline.ink.InkListener
import com.h4ndr3x.inkline.protocol.Ack
import com.h4ndr3x.inkline.protocol.ActionStates
import com.h4ndr3x.inkline.protocol.Clear
import com.h4ndr3x.inkline.protocol.Colour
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
import com.h4ndr3x.inkline.protocol.Protocol
import com.h4ndr3x.inkline.protocol.Reason
import com.h4ndr3x.inkline.protocol.Redo
import com.h4ndr3x.inkline.protocol.Refused
import com.h4ndr3x.inkline.protocol.SavePng
import com.h4ndr3x.inkline.protocol.SaveStep
import com.h4ndr3x.inkline.protocol.SetMode
import com.h4ndr3x.inkline.protocol.ShowOverlay
import com.h4ndr3x.inkline.protocol.State
import com.h4ndr3x.inkline.protocol.Stats
import com.h4ndr3x.inkline.protocol.Target
import com.h4ndr3x.inkline.protocol.ToolState
import com.h4ndr3x.inkline.protocol.Undo
import com.h4ndr3x.inkline.protocol.Welcome
import com.h4ndr3x.inkline.protocol.seq
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update

/** How far pairing has come. */
sealed interface PairingStep {
    data object Calling : PairingStep

    /** The user has to type the code that the PC shows. */
    data class Code(val triesLeft: Int) : PairingStep

    /** The code was right. Now somebody has to choose Allow on the PC. */
    data object Matches : PairingStep

    /** [why] is null if the PC didn't answer or broke off. */
    data class Failed(val why: Reason?) : PairingStep
}

/** What the screen shows of the connection. */
data class LinkState(
    /** The colour and size chosen on the phone. */
    val tool: ToolState = ToolState(Config.FIRST_SIZE, Config.COLOURS[Config.FIRST_COLOUR]),
    /** The PC this phone is paired with. */
    val pcName: String? = null,
    /** Where the PC was reached, or null while it isn't. */
    val address: PcAddress? = null,
    /** Why the phone has stopped trying, until [PcLink.connect]. */
    val stopped: Reason? = null,
    /** Another PC answered at the address of the paired one. */
    val otherPc: Boolean = false,
    /** What the PC says about itself. The last word, also while it can't be reached. */
    val pc: State? = null,
    val stats: Stats? = null,
    /** What became of the picture that was last asked for. */
    val picture: SaveStep? = null,
    val pairing: PairingStep? = null,
    val found: List<FoundPc> = emptyList(),
) {
    val connected get() = address != null
}

/**
 * The phone's end of the connection (PROTOCOL.md 10 and 11).
 *
 * While the app is on the screen it keeps looking for the paired PC: through the
 * cable first, then at the last address, then wherever the PC announces itself.
 * Everything here runs on the main thread.
 */
class PcLink(
    private val ink: InkController,
    private var drawingId: Long,
    private val outbox: Outbox,
    private val memory: Memory,
    private val phoneName: String,
    private val dialler: Dialler,
    private val later: Later,
    private val nowNs: () -> Long = System::nanoTime,
) : InkListener {
    var finder: PcFinder? = null

    /** Hears of it when the drawing goes on under another ID. */
    var onNewId: (Long) -> Unit = {}

    private val current = MutableStateFlow(LinkState(pcName = memory.pc?.name, pc = memory.state))
    val state: StateFlow<LinkState> = current
    val tool get() = current.value.tool

    /** Ghost ink was switched here while no PC was there to be told. */
    private var ghostLater: Boolean? = null

    private var running = false
    private var call: Call? = null
    private val stillToTry = ArrayDeque<PcAddress>()
    private var retryMs = Config.FIRST_RETRY_MS

    /** Counts the searches, so that a delayed one knows whether it is still wanted. */
    private var search = 0

    init {
        memory.aspect?.let { ink.targetAspect = it }
        updateBrush()
    }

    // --- what the app wants

    /** The app is on the screen. */
    fun start() {
        if (running) return
        running = true
        connect()
    }

    /** The app has left the screen. Strokes that are missing on the PC follow next time. */
    fun stop() {
        running = false
        finder?.stop()
        cancelPairing()
        hangUp()
    }

    /** Try again now, also after another phone has taken over. */
    fun connect() {
        current.update { it.copy(stopped = null) }
        if (running && call == null) {
            retryMs = Config.FIRST_RETRY_MS
            finder?.start()
            lookForPc()
        }
    }

    /** An address the user typed for the PC that is paired already. */
    fun connectTo(address: PcAddress) {
        if (!address.isCable) memory.lanAddress = address
        hangUp()
        connect()
    }

    fun forgetPc() {
        memory.pc = null
        memory.lanAddress = null
        hangUp()
        current.update { it.copy(pcName = null, stopped = null, otherPc = false) }
        connect()
    }

    /** The PCs that announce themselves now. */
    fun onFound(found: List<FoundPc>) {
        current.update { it.copy(found = found) }
        val pc = memory.pc ?: return
        val address = found.firstOrNull { it.isOf(pc) }?.address ?: return
        if (current.value.connected || current.value.stopped != null) return
        val calling = call
        if (calling == null) {
            lookForPc()
        } else if (calling.address != address && address !in stillToTry) {
            stillToTry.addFirst(address)
        }
    }

    fun choose(size: Int, colour: Colour) {
        current.update { it.copy(tool = ToolState(size, colour)) }
        updateBrush()
        ask(tool)
    }

    /** Ghost ink fades on the phone without the PC as well, so it can be switched without it. */
    fun setGhost(on: Boolean) {
        if (ask(Ghost(on))) return
        val last = current.value.pc ?: return
        ghostLater = on
        current.update { it.copy(pc = last.copy(ghost = on)) }
        updateBrush()
    }

    fun setMode(mode: Mode) = ask(SetMode(mode))
    fun showOverlay(shown: Boolean) = ask(ShowOverlay(shown))
    fun showHud(on: Boolean) = ask(Hud(on))

    fun savePng() {
        val asked = ask(SavePng())
        current.update { it.copy(picture = if (asked) SaveStep.PLEASE else SaveStep.FAILED) }
    }

    /** The user knows by now what became of the picture. */
    fun forgetPicture() = current.update { it.copy(picture = null) }

    /** The PC decides, and its STATE says what became of it. False if it can't be reached. */
    private fun ask(message: Message): Boolean {
        val wire = call?.takeIf { it.welcomed }?.wire ?: return false
        wire.send(Protocol.encode(message))
        return true
    }

    // --- pairing

    fun pair(address: PcAddress) {
        hangUp()
        search++
        current.update { it.copy(pairing = PairingStep.Calling) }
        call = Call(address, Pairing(memory.phoneId)).also { it.dial(fingerprint = null) }
    }

    /** False if that wasn't the code the PC shows. */
    fun typeCode(code: String): Boolean {
        val call = call ?: return false
        val pairing = call.pairing ?: return false
        if (current.value.pairing !is PairingStep.Code) return false
        val right = pairing.isRight(code)
        when {
            right -> {
                call.wire.send(Protocol.encode(PairConfirm))
                current.update { it.copy(pairing = PairingStep.Matches) }
            }
            pairing.triesLeft > 0 ->
                current.update { it.copy(pairing = PairingStep.Code(pairing.triesLeft)) }
            else -> pairingFailed(Reason.PAIRING_FAILED)
        }
        return right
    }

    /** Also closes the message after a pairing that failed. */
    fun cancelPairing() {
        if (current.value.pairing == null) return
        if (call?.pairing != null) hangUp()
        current.update { it.copy(pairing = null) }
        connect()
    }

    private fun pairingFailed(why: Reason?) {
        hangUp()
        current.update { it.copy(pairing = PairingStep.Failed(why)) }
    }

    // --- finding the PC

    private fun lookForPc() {
        val pc = memory.pc ?: return
        if (!running || call != null || current.value.pairing != null) return
        search++
        stillToTry.clear()
        stillToTry += listOfNotNull(
            PcAddress.CABLE,
            memory.lanAddress,
            current.value.found.firstOrNull { it.isOf(pc) }?.address,
        ).distinct()
        tryNext()
    }

    private fun tryNext() {
        val pc = memory.pc ?: return
        val address = stillToTry.removeFirstOrNull()
        if (address != null) {
            call = Call(address, pairing = null).also { it.dial(pc.fingerprint) }
            return
        }
        val wanted = search
        later.run(retryMs) { if (search == wanted) lookForPc() }
        retryMs = minOf(retryMs * 2, Config.LAST_RETRY_MS)
    }

    private fun FoundPc.isOf(pc: PairedPc) = id.isNotEmpty() && pc.fingerprint.startsWith(id)

    private fun hangUp() {
        val old = call
        call = null
        search++
        // The answer about a picture went with the connection.
        current.update { it.copy(address = null, stats = null, picture = it.picture.takeIf { step -> step != SaveStep.PLEASE }) }
        old?.wire?.close()
    }

    /** One connection, or the attempt to make one. An old one's events are ignored. */
    private inner class Call(val address: PcAddress, val pairing: Pairing?) : WireEvents {
        lateinit var wire: Wire
        var welcomed = false
        private var fingerprint = ""
        private var waitsForRoom = false

        fun dial(fingerprint: String?) {
            wire = dialler.dial(address, fingerprint, this)
        }

        override fun onOpen(fingerprint: String) {
            if (call !== this) return
            this.fingerprint = fingerprint
            if (pairing != null) {
                send(PairStart(Protocol.VERSION, memory.phoneId, pairing.commitment, phoneName))
            } else {
                val token = memory.pc?.token ?: return hangUp()
                send(Hello(Protocol.VERSION, memory.phoneId, token, drawingId, phoneName))
                watch()
            }
        }

        override fun onMessage(message: Message) {
            if (call !== this) return
            when {
                message is Refused -> refused(message.known)
                pairing != null -> pair(pairing, message)
                message is Welcome -> welcome(message)
                welcomed -> fromPc(message)
            }
        }

        override fun onClosed(otherPc: Boolean) {
            if (call !== this) return
            if (pairing != null) return pairingFailed(null)
            val had = welcomed
            hangUp()
            if (otherPc) current.update { it.copy(otherPc = true) }
            if (had) connect() else if (running) tryNext()
        }

        /** The network can go away without a word. */
        private fun watch() {
            later.run(Config.WATCH_EVERY_MS) {
                if (call !== this) return@run
                if (nowNs() - wire.heardNs < Config.SILENCE_MS * 1_000_000) return@run watch()
                wire.drop()
                onClosed(otherPc = false)
            }
        }

        private fun refused(why: Reason) {
            if (pairing != null) return pairingFailed(why)
            hangUp()
            if (why == Reason.NOT_PAIRED) {
                memory.pc = null
                current.update { it.copy(pcName = null) }
            }
            current.update { it.copy(stopped = why) }
        }

        private fun pair(pairing: Pairing, message: Message) {
            when {
                message is PairNonce && current.value.pairing == PairingStep.Calling -> {
                    pairing.onPcNonce(message.nonce, fingerprint)
                    send(PairReveal(pairing.nonce))
                    current.update { it.copy(pairing = PairingStep.Code(pairing.triesLeft)) }
                }
                message is PairResult && current.value.pairing == PairingStep.Matches -> {
                    memory.pc = PairedPc(message.name, fingerprint, message.token)
                    if (!address.isCable) memory.lanAddress = address
                    hangUp()
                    current.update { it.copy(pcName = message.name, pairing = null, otherPc = false) }
                    connect()
                }
                else -> pairingFailed(Reason.PAIRING_FAILED)
            }
        }

        private fun welcome(message: Welcome) {
            if (welcomed) return
            if (!outbox.resume(message.known, message.lastSeq)) {
                // The PC has ink that this phone has lost. As a new drawing it takes over what is here.
                drawingId = InkController.randomId()
                onNewId(drawingId)
                hangUp()
                return connect()
            }
            welcomed = true
            retryMs = Config.FIRST_RETRY_MS
            finder?.stop()
            if (!address.isCable) memory.lanAddress = address
            memory.pc?.let { if (it.name != message.name) memory.pc = it.copy(name = message.name) }
            current.update { it.copy(address = address, pcName = message.name, otherPc = false) }
            ink.toldAgain().forEach(::send)
            sendInk()
            send(tool)
            ghostLater?.let { send(Ghost(it)) }
            ghostLater = null
        }

        private fun fromPc(message: Message) {
            when (message) {
                is Undo, is Redo, is Clear, is ActionStates -> ink.onPcAction(message)
                is Ack -> sendInk()
                is Target -> {
                    memory.aspect = message.aspect
                    ink.targetAspect = message.aspect
                }
                is State -> {
                    memory.state = message
                    current.update { it.copy(pc = message) }
                    updateBrush()
                }
                is Stats -> current.update { it.copy(stats = message) }
                is SavePng -> current.update { it.copy(picture = message.step) }
                else -> Unit
            }
        }

        fun sendInk() {
            outbox.sendTo(wire)
            if (outbox.isSent || waitsForRoom) return
            waitsForRoom = true
            later.run(Config.SEND_AGAIN_MS) {
                waitsForRoom = false
                if (call === this) sendInk()
            }
        }

        private fun send(message: Message) = wire.send(Protocol.encode(message))
    }

    // --- the ink

    override fun onMessage(message: Message, bytes: ByteArray) {
        val call = call?.takeIf { it.welcomed }
        when {
            // Where the pen is now. Late it would be wrong, so it never waits.
            message is Hover || message is HoverExit -> if (outbox.isSent) call?.wire?.send(bytes)
            message.seq > 0 -> {
                outbox.add(message, bytes)
                call?.sendInk()
            }
        }
    }

    private fun updateBrush() {
        val look = current.value.pc
        ink.brush = if (look == null) {
            Brush(tool.colour, Config.MAX_WIDTHS[tool.size])
        } else {
            val width = look.maxWidths[tool.size]
            Brush(
                colour = tool.colour,
                maxWidth = width,
                minWidth = width * look.minWidthRatio,
                pressureCurve = look.pressureCurve,
                minCutoffHz = look.minCutoffHz,
                beta = look.beta,
                dCutoffHz = look.dCutoffHz,
                ghost = look.ghost,
                ghostSeconds = look.ghostSeconds,
            )
        }
    }
}
