# Inkline protocol, version 1

The bytes between the phone and the PC, the `.ink` file, and the rules both sides follow to end up with the same drawing. This file is the only source for all three. Python (`pc/inkline/`) and Kotlin (`android/.../inkline/`) both implement it and are tested against the same files in `fixtures/`.

Sections 4 to 7 are about ink and the drawing, sections 9 to 11 about tools, the connection and pairing. How to add a message: section 8.

## 1. Transport
- One message is one **binary** WebSocket frame. A text frame is an error.
- The WebSocket runs inside TLS (`wss`), at the path `/`, without compression, on TCP port 47800 (D8). The PC is the server. Its certificate is made by itself, so the phone checks the certificate's fingerprint instead of a chain (section 11).
- **Finding the PC on the LAN:** the PC announces the service `_inkline._tcp.local.` over mDNS, on the same addresses it listens on. The instance name is the PC's name, with a space for each dot, and the port is in the service record. The TXT record has `v=1` (the protocol's version) and `id=` with the first 16 characters of the certificate's fingerprint in hexadecimal. A paired phone uses `id` only to pick its own PC among several. It is no proof: the phone checks the whole fingerprint when it connects.
- The PC accepts TLS 1.3 only, and refuses a WebSocket request that has an `Origin` header. Web pages in a browser always send one, and the app doesn't.
- TCP keeps the frames complete and in order. Nothing is sent over UDP (D2).

## 2. Conventions
- **Little-endian**, no padding, no text in ink messages. Offsets below are in bytes.
- `u8`, `u16`, `u32`, `u64`: unsigned integers. `i64`: signed. `f32`: IEEE 754 single precision.
- **Byte 0 is always the message type.**
- **IDs** (stroke, action, drawing) are random `u64` numbers. 0 is never used. Kotlin keeps the same 64 bits in a `Long`.
- **Times** (`t_ns`) are `i64` nanoseconds on the phone's `CLOCK_MONOTONIC`: `getEventTimeNanos()`, `getHistoricalEventTimeNanos()` and `System.nanoTime()` all use it. Section 10.4 says how the PC converts them.
- **Positions** are `f32` shares of the target: x from 0 (left) to 1 (right), y from 0 (top) to 1 (bottom). They are **not clamped**. A stroke that leaves the target keeps its true coordinates and is clipped when it is drawn.
- **Widths** are `f32` shares of the target's **height**. 0.005 is 7.2 px on a 1440 px high screen.
- **seq** is a `u32` that counts ink and action messages within one drawing, starting at 1, separately in each direction. It may skip numbers but never goes back. 0 means "outside the count": something the other side may have missed, told again after a reconnect (section 10.3). HOVER and HOVER_EXIT have no seq: they are never queued or repeated.
- **Flags:** a bit that isn't listed is sent as 0 and ignored when it is received.
- `flag`: a `u8` that is 0 (no) or 1 (yes). Any other value is malformed.
- `hex16`, `hex32`: 16 or 32 raw bytes. In code, in JSON and in the hashes of section 11 they are written as 32 or 64 lowercase hexadecimal characters.
- `text`: a `u8` with the number of bytes, 0 to 64, then that many bytes of UTF-8. It is always the last field. Invalid UTF-8 is malformed.
- **An unknown type is skipped.** It is not an error, so new messages can be added without a new version.
- **A malformed frame is an error.** That is: an empty frame, a length that isn't exactly the one given below, a count above its limit, a number that is NaN or infinite, or a value outside the rules of its table. The receiver uses nothing from the frame. The sender must refuse to build one.
- The largest message is 65,536 bytes. The WebSocket layer refuses a longer one, and in a `.ink` file it counts as damage. The decoders don't check it.

## 3. Message types
`tools/verify.py` reads this table: every type in it must have a file in `fixtures/messages/`. Keep the format `| 0xNN | NAME |`.

| Type | Name | Direction | seq | Section |
|---|---|---|---|---|
| 0x01 | STROKE_BEGIN | phone to PC | yes | 4.1 |
| 0x02 | SAMPLES | phone to PC | yes | 4.2 |
| 0x03 | STROKE_END | phone to PC | yes | 4.3 |
| 0x04 | HOVER | phone to PC | no | 4.4 |
| 0x05 | HOVER_EXIT | phone to PC | no | 4.5 |
| 0x20 | ERASE | phone to PC | yes | 4.6 |
| 0x21 | UNDO | both | yes | 4.7 |
| 0x22 | REDO | both | yes | 4.7 |
| 0x23 | CLEAR | both | yes | 4.8 |
| 0x24 | ACTION_STATES | both | no | 4.9 |
| 0x40 | TOOL_STATE | phone to PC | no | 9.1 |
| 0x41 | GHOST | phone to PC | no | 9.2 |
| 0x42 | MODE | phone to PC | no | 9.2 |
| 0x43 | OVERLAY | phone to PC | no | 9.2 |
| 0x44 | SAVE_PNG | both | no | 9.3 |
| 0x45 | HUD | phone to PC | no | 9.2 |
| 0x46 | TARGET | PC to phone | no | 9.4 |
| 0x47 | STATE | PC to phone | no | 9.5 |
| 0x60 | HELLO | phone to PC | no | 10.1 |
| 0x61 | WELCOME | PC to phone | no | 10.1 |
| 0x62 | REFUSED | PC to phone | no | 10.2 |
| 0x63 | ACK | PC to phone | no | 10.3 |
| 0x64 | PING | PC to phone | no | 10.4 |
| 0x65 | PONG | phone to PC | no | 10.4 |
| 0x66 | STATS | PC to phone | no | 10.5 |
| 0x80 | PAIR_START | phone to PC | no | 11 |
| 0x81 | PAIR_NONCE | PC to phone | no | 11 |
| 0x82 | PAIR_REVEAL | phone to PC | no | 11 |
| 0x83 | PAIR_CONFIRM | phone to PC | no | 11 |
| 0x84 | PAIR_RESULT | PC to phone | no | 11 |

Ranges:

| Range | Use |
|---|---|
| 0x01 to 0x1F | Ink |
| 0x20 to 0x3F | Actions on the drawing |
| 0x40 to 0x5F | Tools and state |
| 0x60 to 0x7F | Connection |
| 0x80 to 0x9F | Pairing |
| 0xC0 to 0xDF | Kept free for a later graphics-tablet mode (D1). Not used |

Everything else is unassigned. 0x00 and 0xFF are never used.

## 4. Ink and actions

### 4.1 STROKE_BEGIN (0x01), 42 bytes
The pen touched down to draw. The message carries everything that decides how the stroke looks, so the phone, the PC and a replay draw the same line whatever their own settings are.

| Offset | Type | Field | Rule |
|---|---|---|---|
| 0 | u8 | type | 0x01 |
| 1 | u32 | seq | |
| 5 | u64 | stroke_id | |
| 13 | u8 | flags | bit 0: ghost ink |
| 14 | u8 x 4 | red, green, blue, alpha | sRGB, alpha 255 is solid |
| 18 | f32 | min_width | 0 or more, width at no pressure |
| 22 | f32 | max_width | above 0, and not below min_width |
| 26 | f32 | pressure_curve | above 0 |
| 30 | f32 | min_cutoff_hz | above 0 (section 7) |
| 34 | f32 | beta | 0 or more |
| 38 | f32 | d_cutoff_hz | above 0 |

### 4.2 SAMPLES (0x02), 16 + 29 x count bytes
Pen positions of one stroke, oldest first. One MotionEvent makes one message: its historical samples, then its current one. Count is 0 to 256; a sender with more splits them over several messages.

| Offset | Type | Field | Rule |
|---|---|---|---|
| 0 | u8 | type | 0x02 |
| 1 | u32 | seq | |
| 5 | u8 | flags | bit 0: queued. Sent late, after a reconnect, so it is left out of the latency figures |
| 6 | u64 | stroke_id | |
| 14 | u16 | count | 0 to 256 |
| 16 | | samples | count times the record below |

| Offset in sample | Type | Field | Meaning |
|---|---|---|---|
| 0 | i64 | t_ns | Time of this sample. Never earlier than the one before it |
| 8 | f32 | x | |
| 12 | f32 | y | |
| 16 | f32 | pressure | 0 to 1 as Android reports it. Clamped to 0 to 1 when a width is calculated, not here |
| 20 | f32 | tilt | Radians from upright, 0 to pi / 2 (`AXIS_TILT`) |
| 24 | f32 | orientation | Radians, -pi to pi (`AXIS_ORIENTATION`) |
| 28 | u8 | flags | bit 0: pen down, the stroke's first sample. bit 1: pen up, its last. bit 2: side button held |

The queued flag sits at a fixed place, so a stored message can be marked without encoding it again.

### 4.3 STROKE_END (0x03), 25 bytes
The pen was lifted, or Android cancelled the touch. Either way the stroke stays. After a cancel no sample has the pen-up flag, so this message, not the flag, ends a stroke.

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | u8 | type | 0x03 |
| 1 | u32 | seq | |
| 5 | u64 | stroke_id | |
| 13 | u32 | sample_count | Samples sent in this stroke. The PC compares it with what it has |
| 17 | i64 | t_ns | When the pen was lifted. Ghost ink fades from here |

### 4.4 HOVER (0x04), 18 bytes
Where the pen is while it isn't drawing: hovering, or touching the screen as an eraser. One message for each MotionEvent, with its newest position.

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | u8 | type | 0x04 |
| 1 | i64 | t_ns | |
| 9 | f32 | x | |
| 13 | f32 | y | |
| 17 | u8 | flags | bit 0: erasing. The side button is held or the pen's eraser end is used |

### 4.5 HOVER_EXIT (0x05), 9 bytes
The pen left the screen's range or touched down to draw. The PC hides the ring at once. It also hides it 1 second after the last HOVER.

| Offset | Type | Field |
|---|---|---|
| 0 | u8 | type (0x05) |
| 1 | i64 | t_ns |

### 4.6 ERASE (0x20), 15 + 8 x count bytes
Removes whole strokes. The phone finds which strokes the eraser touches and names them. One eraser drag sends several of these with the same action_id while it moves, and their lists add up to one action.

| Offset | Type | Field | Rule |
|---|---|---|---|
| 0 | u8 | type | 0x20 |
| 1 | u32 | seq | |
| 5 | u64 | action_id | |
| 13 | u16 | count | 0 to 256; more strokes go into another message |
| 15 | u64 x count | stroke_ids | |

### 4.7 UNDO (0x21) and REDO (0x22), 17 bytes
UNDO takes back one action, REDO brings it back. They name the action, so that messages can be repeated or cross each other.

| Offset | Type | Field | Rule |
|---|---|---|---|
| 0 | u8 | type | 0x21 or 0x22 |
| 1 | u32 | seq | |
| 5 | u64 | action_id | A stroke's stroke_id, or the action_id of an ERASE or CLEAR |
| 13 | u32 | revision | 1 or more: one above the action's revision before |

### 4.8 CLEAR (0x23), 15 + 8 x count bytes
Removes the strokes it names, all of them in one action. The bytes are those of ERASE with 0x23 in front. A drawing of more than 256 strokes takes several messages with the same action_id. A stroke that is still being drawn is not named, and neither is one the sender doesn't know, so both stay.

### 4.9 ACTION_STATES (0x24), 3 + 13 x count bytes
Which actions are undone. Both sides send it after WELCOME. Actions that were never undone have revision 0 and are left out.

| Offset | Type | Field | Rule |
|---|---|---|---|
| 0 | u8 | type | 0x24 |
| 1 | u16 | count | 0 to 1024; more go into another message |
| 3 | | states | count times the record below |

| Offset in state | Type | Field |
|---|---|---|
| 0 | u64 | action_id |
| 8 | u32 | revision |
| 12 | flag | undone |

## 5. The drawing
Both sides hold the same drawing and change it only through messages, their own included. `fixtures/document/` has the shared scenarios.

- Strokes lie in the order of their STROKE_BEGIN. A later one is on top.
- **A repeated message changes nothing.** A STROKE_BEGIN whose ID is already there is ignored. So is a SAMPLES or STROKE_END whose seq is not above the last one that stroke took in, or that comes after the stroke's end.
- SAMPLES or STROKE_END for an unknown stroke is ignored. That happens at the start of a recording made in the middle of a stroke.
- A stroke is **complete** when it has ended and holds exactly `sample_count` samples.
- HOVER and HOVER_EXIT don't change the drawing.

**Actions.** Every stroke, every ERASE and every CLEAR is an action with its own ID, and is either active or undone. A stroke is visible when it is active and no active ERASE or CLEAR names it. An ERASE, CLEAR or UNDO may arrive before the stroke it names.

**Who wins.** Every action has a revision, 0 at first. UNDO, REDO and each entry of ACTION_STATES carry the new state and its revision. A higher revision than the one known is taken, a lower one ignored. If they are equal, the PC's state wins: the phone takes it, and the PC ignores the phone's.

**What undo takes back.** Undo on the phone takes back the last action made on the phone, undo on the PC the last one in the PC's drawing, whoever made it. Both skip an action that is undone already, a stroke that is still being drawn, and an action whose undo would change nothing that can be seen, such as a stroke below a CLEAR. Redo brings back what was last undone on the same side. A new action, from either side, empties the redo list.

**Ghost ink.** A stroke with bit 0 in its flags gets paler from the moment the pen was lifted (the `t_ns` of its STROKE_END), in a straight line: its strength is 1 − age / `ghost_seconds` of the last STATE. At 0 it has **faded**, and nothing brings it back. Each side works that out for itself, and no message says so. A faded stroke is not visible, whatever is undone or redone, and clear doesn't name it. Undo and redo on the same side skip it, and also skip an ERASE or CLEAR whose strokes have all faded.

After a reconnect the phone may send ghost strokes that are older than that (10.3). The PC shows a stroke whose samples were queued only once it knows the phone's clock (10.4), and then only if it still has time. A time that lies ahead of the PC's by more than a second is from before the phone was started again, so that stroke has faded too.

## 6. The `.ink` file
A recording of messages with the time each one was made. The phone writes it, the PC replays it.

**Header, 28 bytes**

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | 4 bytes | magic | `INKL` |
| 4 | u16 | version | The protocol version, 1 |
| 6 | u16 | reserved | 0, ignored when read |
| 8 | f32 | aspect | Width divided by height of the target the recording was made for. Above 0. If the phone has never had a target, its default, 16:9 |
| 12 | i64 | start_t_ns | Start of the recording on the clock of `t_ns` |
| 20 | i64 | start_unix_ms | The same moment as Unix time in milliseconds, for showing a date |

**Then one record for each message, until the file ends**

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | u32 | length | Bytes in the message, 1 to 65,536 |
| 4 | i64 | t_ns | When the phone made the message. Never earlier than the record before |
| 12 | length bytes | message | Exactly as on the wire |

- A replay at real speed waits `t_ns - start_t_ns` for each record. It must not use the samples' own times for that, because they are from before the message was made.
- **A file that is cut off or damaged** is used up to the last whole record before that point, and the reader says where it stopped. A malformed message counts as damage. An unknown type does not: it is kept and skipped.
- A wrong magic, a file shorter than the header, an aspect that isn't above 0, or a version above the reader's own is refused with a message that says so.

## 7. From samples to a line
Both sides calculate the line for themselves from the raw samples, in **64-bit floating point**, with exactly these steps. `fixtures/smoothing/` has samples and the points they must give. The two sides may differ by at most 1e-9.

**Units.** Lengths are in target heights: `X = x * aspect`, `Y = y`, where aspect is the target's width divided by its height. The same movement is then smoothed the same way in every direction. `f32` values are widened to 64 bits as they are, not rounded to fewer decimals.

**Constants.** They belong to the protocol, not to the settings.

| Name | Value | Use |
|---|---|---|
| MIN_DT | 0.0001 s | Shortest time step |
| MIN_STEP | 0.0002 | Knots closer than this are merged |
| CURVE_STEP | 0.002 | Longest straight piece of a curve |
| MAX_SUBDIVISIONS | 32 | Most pieces between two knots |

**Step 1: one-euro filter.** For each sample, with `dt = max((t - t_previous) / 1e9, MIN_DT)` in seconds and `alpha(f) = dt / (dt + 1 / (2 * pi * f))`:

```text
position (X and Y together):
  first sample:  speed = (0, 0)                 value = (X, Y)
  after that:    speed += alpha(d_cutoff_hz) * ((raw - raw_previous) / dt - speed)
                 cutoff = min_cutoff_hz + beta * sqrt(speed.x^2 + speed.y^2)
                 value += alpha(cutoff) * (raw - value)
pressure (by itself, with the same three numbers):
  the same steps with one value; cutoff uses the size of its own speed
```

`raw_previous` is the unfiltered sample before. Samples of one batch may have the same time; MIN_DT covers that.

**Step 2: width.** `width = min_width + (max_width - min_width) * clamp(pressure, 0, 1) ^ pressure_curve`, with the filtered pressure. The width is the line's full thickness, not its radius.

**Step 3: knots.** Each filtered sample becomes a knot (X, Y, width). If it lies closer than MIN_STEP to the last knot, it isn't added, and the last knot takes the larger of the two widths. That lets a dot grow while the pen presses.

**Step 4: the end.** When the stroke ends, the last raw position is added as one more knot under the same rule, with the last knot's width. The line then ends where the pen left (within MIN_STEP), not where the filter had got to.

**Step 5: curve.** A centripetal Catmull-Rom curve runs through the knots. For the piece from knot P1 to P2, with neighbours P0 and P3:

```text
missing P0 = 2 * P1 - P2        missing P3 = 2 * P2 - P1
d0 = sqrt(|P1 - P0|)   d1 = sqrt(|P2 - P1|)   d2 = sqrt(|P3 - P2|)
m1 = d1 * ((P1 - P0) / d0 - (P2 - P0) / (d0 + d1) + (P2 - P1) / d1)
m2 = d1 * ((P2 - P1) / d1 - (P3 - P1) / (d1 + d2) + (P3 - P2) / d2)
a = 2 * P1 - 2 * P2 + m1 + m2     b = -3 * P1 + 3 * P2 - 2 * m1 - m2
n = clamp(ceil(|P2 - P1| / CURVE_STEP), 1, MAX_SUBDIVISIONS)
for i = 1 to n - 1, u = i / n:
  point = ((a * u + b) * u + m1) * u + P1     width = width1 + (width2 - width1) * u
then P2 itself
```

The line is the first knot followed by the points of every piece. A stroke with one knot is a dot: a filled circle with that width.

**Drawing while the pen moves.** The piece from one knot to the next is final as soon as the knot after it exists. Only final points may go to a front buffer. The rest, up to the newest knot, can still change and is drawn again each time.

**Painting.** Round ends and round joins, anti-aliased, clipped at the target's edge. The width of a piece, from one point to the next, is the mean of its two ends in px. A line is painted in runs. A run is one path, starts with a piece and takes in the next ones while their width differs from that of its **first** piece by at most 0.25 px. It is painted with the mean width of its pieces. Painting each piece by itself makes the edges about 5 % too heavy, because the round ends overlap. Where the width is 0 nothing is painted (Qt and Android would both draw a line one pixel wide). A stroke with an alpha below 255 is painted solid to its own layer first, so that it doesn't darken where it crosses itself. A line that is still being drawn may be painted in several pieces, and the PC keeps those pieces when it is longer than 1,500 points. Its edges are then slightly heavier where two pieces meet.

**Defaults.** Smoothing 3 Hz, 30 and 10 Hz; pressure curve 0.7; maximum width 0.0025, 0.005 or 0.01 for the three sizes; minimum width a quarter of the maximum. The PC's `config.toml` owns them all and sends them to the phone (STATE, 9.5). `Config.kt` has the same defaults for a phone that has never connected.

## 8. Fixtures, and adding a message
`python tools/make_fixtures.py` writes everything in `fixtures/`. It packs the bytes itself from the tables above and doesn't use the app's encoder, so an error in the encoder can't get into the golden files. `--check` compares instead of writing.

| Folder | Files | Meaning |
|---|---|---|
| `messages/` | `<name>.bin` + `<name>.json` | One frame. Both sides build the message from the JSON and must get the same bytes, and the other way round. With `"error"` in the JSON the frame is malformed and must be refused. `UNKNOWN` must be skipped |
| `document/` | `<name>.json` | A list of steps: messages, each applied in turn. A message with `"from": "pc"` was made by the PC. Every other step is a check or a command: `side` says whose drawing it is (`pc` if there is none), `visible` lists the strokes that must be visible then, bottom first, `complete` those that are complete, `undo` and `redo` the action that this side's own undo or redo must name (or null), `clear` the strokes that its own clear must name, with its `action_id`, `states` what ACTION_STATES must hold, and `faded` names ghost strokes that have faded by then |
| `smoothing/` | `<name>.json` | `samples` in, `points` out (X, Y, width) |
| `defaults.json` | | The default numbers of a line. `pc/config.toml` and `Config.kt` must both have them |
| `ink/` | `<name>.ink` + `<name>.json` + `<name>.png` | A recording, what it must give, and its picture. `probes` are places that must or must not have ink, worked out by hand and not from the renderer |

In the JSON, a `u64` is a hexadecimal string (`"0xffffffffffffffff"`) and an `i64` a decimal string, because a JSON number can't hold them. An `f32` is written with all the digits of its exact value: read it as a double and narrow it. A sample is `[t_ns, x, y, pressure, tilt, orientation, flags]`, a colour `[red, green, blue, alpha]`.

To add a message: a row in section 3, its table in section 4, an entry in `make_fixtures.py`, then the message on both sides, and on the phone its encoder, decoder and JSON reader. `verify.py` fails while a type in section 3 has no fixture. Change the version in this file, `protocol.py` and `Protocol.kt` only when an existing message changes its bytes or its meaning.

## 9. Tools and state
The phone asks, the PC decides. After every request that changes something, and after every change made on the PC itself, the PC sends STATE. The phone shows what STATE says and not what it asked for.

### 9.1 TOOL_STATE (0x40), 6 bytes
The colour and size chosen on the phone, sent after WELCOME and on every change. The PC only keeps it: every stroke carries its own look.

| Offset | Type | Field | Rule |
|---|---|---|---|
| 0 | u8 | type | 0x40 |
| 1 | u8 | size | 0 small, 1 medium, 2 large |
| 2 | u8 x 4 | red, green, blue, alpha | |

### 9.2 GHOST (0x41), MODE (0x42), OVERLAY (0x43) and HUD (0x45), 2 bytes each

| Type | Byte 1 | Meaning |
|---|---|---|
| GHOST | flag: on | New strokes fade out. The phone also sends it after WELCOME, once, if ghost ink was switched there while no PC was connected |
| MODE | u8: 0 Overlay, 1 Board | Where the drawing is shown |
| OVERLAY | flag: shown | |
| HUD | flag: on | Both sides show the latency |

### 9.3 SAVE_PNG (0x44), 2 bytes
Byte 1 is the step: 0 "save a picture", from the phone; 1 "saved" or 2 "that failed", the PC's answer.

### 9.4 TARGET (0x46), 5 bytes
| Offset | Type | Field | Rule |
|---|---|---|---|
| 0 | u8 | type | 0x46 |
| 1 | f32 | aspect | Width divided by height of what the PC shows the drawing on. Above 0 |

Sent after WELCOME, and when the monitor, the mode or the Board's shape changes.

### 9.5 STATE (0x47), 41 bytes
| Offset | Type | Field | Rule |
|---|---|---|---|
| 0 | u8 | type | 0x47 |
| 1 | u8 | mode | 0 Overlay, 1 Board |
| 2 | flag | overlay_shown | |
| 3 | flag | ghost | |
| 4 | flag | hud | |
| 5 | f32 | ghost_seconds | 0 or more. So long after the pen was lifted ghost ink is gone (5) |
| 9 | f32 x 3 | max_width_small, max_width_medium, max_width_large | above 0 |
| 21 | f32 | min_width_ratio | 0 to 1 |
| 25 | f32 | pressure_curve | above 0 |
| 29 | f32 | min_cutoff_hz | above 0 |
| 33 | f32 | beta | 0 or more |
| 37 | f32 | d_cutoff_hz | above 0 |

## 10. The connection

### 10.1 HELLO (0x60) and WELCOME (0x61)
The phone's first message is HELLO, or PAIR_START if it isn't paired (section 11). The PC accepts nothing before that, and closes a connection that stays silent.

| Offset in HELLO | Type | Field | Meaning |
|---|---|---|---|
| 0 | u8 | type | 0x60 |
| 1 | u16 | version | The phone's protocol version |
| 3 | hex16 | phone_id | Random, made once by the app |
| 19 | hex32 | token | From PAIR_RESULT |
| 51 | u64 | drawing_id | The phone's drawing |
| 59 | text | name | The phone's name, for the PC's menu |

| Offset in WELCOME | Type | Field | Meaning |
|---|---|---|---|
| 0 | u8 | type | 0x61 |
| 1 | u16 | version | The PC's protocol version |
| 3 | flag | known | The PC has this drawing |
| 4 | u32 | last_seq | The last seq the PC has of it. 0 if it has none |
| 8 | text | name | The PC's name |

A new connection of a paired phone replaces the one before.

### 10.2 REFUSED (0x62), 4 bytes
The PC's last message before it closes the connection. Offset 1: `u8` reason. Offset 2: `u16`, the PC's protocol version.

| Reason | Name | Meaning |
|---|---|---|
| 1 | NOT_PAIRED | Unknown phone or wrong token |
| 2 | VERSION | The two versions don't fit |
| 3 | REPLACED | Another connection has taken over. The phone doesn't connect again by itself |
| 4 | PAIRING_CLOSED | Pairing isn't open on the PC |
| 5 | PAIRING_BUSY | Another phone is being paired |
| 6 | PAIRING_FAILED | A message out of order, a wrong commitment, or it took too long |
| 7 | PAIRING_DENIED | Not allowed on the PC |
| 8 | TOO_MANY_CODES | Five codes were shown. Pairing is closed until it is opened again |

An unknown reason is treated like 6.

### 10.3 What was missed
- The phone keeps every ink and action message of its drawing. **ACK (0x63, 5 bytes)** has at offset 1 the `u32` seq up to which the PC has taken in everything. The PC sends it after each STROKE_END and each action, and after every 32 other messages with a seq.
- After WELCOME both sides first tell what the other one may not know: every CLEAR made on the PC, with seq 0, then ACTION_STATES.
- If `known` is 1, the phone goes on with the messages after `last_seq`, also in the middle of a stroke. If it is 0, the PC has emptied its copy, and the phone sends all of them. SAMPLES made before this WELCOME get the queued flag.
- The phone may have lost the end of its drawing, for instance because its storage was full when the app ended. If it doesn't have the message `last_seq` itself, it closes the connection, gives its drawing a new ID and connects again. After each start of the app its seqs go on from a random number above the last one it kept, so that a lost seq is never used for something else.
- The PC ignores a message whose seq is above 0 and not above the last one.
- Then the PC sends TARGET and STATE, and the phone TOOL_STATE.

### 10.4 PING (0x64) and PONG (0x65)
| Offset | Type | Field | In | Meaning |
|---|---|---|---|---|
| 0 | u8 | type | both | |
| 1 | u32 | ping_id | both | |
| 5 | i64 | sent_ns | both | The PC's clock when PING was sent |
| 13 | i64 | received_ns | PONG | The phone's clock when PING arrived |
| 21 | i64 | answered_ns | PONG | The phone's clock when PONG was sent |

PING has 13 bytes, PONG 29. The PC sends ten pings at once after WELCOME, then one a second. With `now` on the PC's clock when PONG arrives:

```text
round trip = (now - sent_ns) - (answered_ns - received_ns)
offset     = ((received_ns - sent_ns) + (answered_ns - now)) / 2        phone's clock minus the PC's
```

The offset of the fastest round trip of the last 30 seconds counts. It is wrong by at most half that round trip, and that error is reported with every latency figure. A side that has heard nothing for 5 seconds closes the connection.

### 10.5 STATS (0x66), 25 bytes
The latency figures of this connection, once a second while it lasts. The phone shows them beside its connection status. All times are in milliseconds.

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | u8 | type | 0x66 |
| 1 | u32 | count | Samples the figures cover |
| 5 | f32 | request_p50 | From the pen sample to the PC's paint request |
| 9 | f32 | request_p95 | |
| 13 | f32 | paint_p50 | From the pen sample to the end of the paint |
| 17 | f32 | paint_p95 | |
| 21 | f32 | clock_error | Half the round trip of 10.4 |

## 11. Pairing
Commit and reveal. `cert_fp` is the SHA-256 of the PC's certificate (DER) as the phone sees it in the TLS handshake. All parts are joined as ASCII text, hexadecimal in lower case.

```text
commit = SHA256("inkline-commit-v1:" + nonce_a + ":" + phone_id)
digest = SHA256("inkline-pair-v1:" + phone_id + ":" + cert_fp + ":" + nonce_a + ":" + nonce_b)
code   = the first 4 bytes of digest as a big-endian number, modulo 1000000, written with six digits
```

| Message | Bytes | Fields after the type |
|---|---|---|
| PAIR_START | 52 + name | u16 version, hex16 phone_id, hex32 commit, text name |
| PAIR_NONCE | 17 | hex16 nonce_b |
| PAIR_REVEAL | 17 | hex16 nonce_a |
| PAIR_CONFIRM | 1 | none |
| PAIR_RESULT | 34 + name | hex32 token, text name of the PC |

1. The phone sends PAIR_START, the PC answers PAIR_NONCE, the phone sends PAIR_REVEAL.
2. The PC checks the commitment in constant time and shows the code with the phone's name.
3. The user types the code on the phone. The phone compares it with its own. After three wrong tries it closes the connection.
4. If the code is right, the phone sends PAIR_CONFIRM. Only then can **Allow** be chosen on the PC.
5. After Allow the PC sends PAIR_RESULT with a new token of 32 random bytes and keeps the token's SHA-256. The phone keeps the token and `cert_fp`, closes this connection and comes back with HELLO. From then on it accepts no other certificate.

`fixtures/pairing.json` has the numbers of one example.
