# Protocol reverse-engineering

Remote: **DY1235 3B/42 V1**, 433.92MHz OOK, 19 buttons (6 speeds, off, light on/off, 3 color temps,
forward/reverse, sleep, brightness up/down, 3 timers).

## Capturing raw pulses

`rtl_433_ESP` (running on the ESP32+CC1101) can't decode this protocol (not in its ~200-decoder
library) — but built with `-DPUBLISH_UNPARSED=true`, it publishes the *raw, undecoded* pulse train
whenever it hears something it can't parse. That's the way in: capture the remote's presses as raw
pulses, then reverse-engineer the bit layout by hand.

## Frame structure

Every button press is a **41-bit frame**, sent 5 times back-to-back, identically (except for the
rolling counter — see below). OOK PWM, MSB first.

**Timing** (µs):
| Element | Mark | Gap |
|---|---|---|
| Sync | +7377 | -1078 |
| Bit = 1 | +730 | -330 |
| Bit = 0 | +340 | -720 |

Decode rule: **mark > gap → bit is 1**, mark < gap → bit is 0. (Using the *relative* mark-vs-gap
comparison rather than a fixed µs threshold turned out to matter — see [RX/TX asymmetry](#rx-tx-asymmetry).)

**Bit layout** (1-indexed, 41 bits total):

| Bits | Field |
|---|---|
| 1-24 | Device/remote ID (constant per remote — `011100100100000000001101` for this unit) |
| 25-30 | Command (6 bits, one value per button, see table below) |
| 31-32 | Rolling counter (2 bits) |
| 33-38 | Command XOR `001111` (derived checksum-ish field, always this XOR of bits 25-30) |
| 39-40 | Bitwise inverse of the counter (bits 31-32) |
| 41 | Always 0 |

The counter **decrements by 1 (mod 4)** on every single press, across *all* buttons — it's a global
anti-replay counter, not per-button. This was the key insight: 6 presses of the same button produced
what looked like 4 different "commands" until diffing them against each other showed only bits 31-32
(and their inverse at 39-40) were changing, in a `2,1,0,3,2,1,...` sequence.

**Consequence for TX**: naively replaying one captured frame verbatim does nothing — the fan's
receiver rejects a counter value it's already seen (anti-replay). A working transmitter must rotate
the counter (and recompute its inverse) on every send.

## Command table (bits 25-30)

| Button | Bits |
|---|---|
| Speed 1 | `010000` |
| Speed 2 | `101011` |
| Speed 3 | `100111` |
| Speed 4 | `001000` |
| Speed 5 | `100000` |
| Speed 6 | `100011` |
| Fan off | `000100` |
| Light on | `011111` |
| Light off | `101111` |
| Warm white | `011011` |
| Neutral white | `011001` |
| Daylight | `100001` |
| Forward/reverse | `010100` |
| Sleep | `001100` |
| Brightness + | `011100` |
| Brightness - | `001010` |
| Timer 1h | `000111` |
| Timer 3h | `000110` |
| Timer 6h | `000101` |

## Tap vs. hold

Most buttons are a quick tap: send with a new counter value, small repeat count (~8), done.

**Forward/reverse behaves differently** — it needs a single held-down transmission (one fixed counter
value, ~50 repeats) rather than two separate taps with rotating counters. Empirically, rotating the
counter mid-"hold" makes the fan not register a clean reverse; the physical remote's button is a
momentary hold, not two taps, and the receiver logic apparently expects that pattern.

## RX/TX asymmetry

The initial assumption when RX (capturing the physical remote) failed at any real distance was
**range/antenna** — natural read, since RX getting nothing looks like a signal problem. That was
wrong. TX from the same board, same antenna, reached ~10m through 4 walls without issue (turned a
light on/off from two rooms away). By reciprocity, if TX has that much margin, RX antenna/range can't
be the bottleneck.

The actual cause: **the demodulator**, not the radio. Comparing the two OMG gateways at the same weak
signal spot:

- **ESPiLight (Pilight)**: 134 frames arrived (all carrying the recognizable 7377µs sync pulse), but
  only **1** decoded cleanly. The rest were corrupted — pulse counts of 88-126 instead of the correct
  84, 6-10 distinct pulse "types" clustered by Pilight instead of the true 4, merged/spurious
  transitions.
- **rtl_433_ESP**: same spot, same signal — **43 clean frames**.

The long sync pulse carries enough energy to survive a weak/noisy channel; the short, fine-grained
data pulses (340µs/730µs) don't — Pilight's fixed-threshold OOK slicer and AGC can't cleanly separate
them from noise at low SNR, while rtl_433_ESP's demodulator handles it. TX doesn't hit this problem
because *it's* generating one strong, clean local carrier; the asymmetry is inherent to CC1101 OOK RX
of a weak incoming signal, not a wiring or antenna issue.

**Fix**: run both gateways on the same board — `rtl_433_ESP` as the active receiver (robust RX),
ESPiLight (Pilight) raw mode for TX only. See [firmware/prod_env.ini](../firmware/prod_env.ini)'s
`fan-rxtx` env.

## RX decoding in practice

`rtl_433_ESP`'s raw capture at range is noisy: ~7 jittery pulse "types" instead of a clean 4, extra
merged/split pulses. The [signalDecoder.cpp patch](../firmware/signalDecoder.patch) exposes the raw
pulse train over MQTT as a compact string; the bridge's `decode_rx()` then:

1. Splits the pulse stream into frames on any mark > 3000µs (the sync pulse).
2. Keeps only 41-bit frames.
3. Decodes each bit via **relative mark > gap** (not a fixed µs threshold — this matters more at
   range, where absolute pulse widths drift under weak SNR but the mark-vs-gap *ratio* stays intact).
4. Matches the leading 24 bits against the known device ID, then looks up bits 25-30 in the command
   table.

Occasional misdecodes at weak signal still happen (rare stray wrong-button reads) — harmless in
practice since Home Assistant just re-syncs on the next real press, and there's a 1.5s dedup window
since one press produces several repeated frames.
