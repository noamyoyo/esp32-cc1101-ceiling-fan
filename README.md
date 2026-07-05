# ESP32 + CC1101 Ceiling Fan Bridge

Reverse-engineered the 433.92MHz RF remote for a ceiling fan (**DY1235 3B/42 V1**, a common white-label
protocol used on cheap Chinese ceiling fan remotes) and built full two-way control from Home Assistant,
using an ESP32 + CC1101 running [OpenMQTTGateway](https://github.com/1technophile/OpenMQTTGateway) (OMG).

No hub, no cloud, no vendor app. One ~$5 ESP32 + CC1101 module, MQTT, and a small Python bridge.

## What it does

- **TX**: Home Assistant controls the fan (6 speeds, light on/off + 3 color temps, forward/reverse,
  sleep mode, brightness step) by sending the exact RF frames the physical remote sends.
- **RX**: presses on the *physical* remote are also decoded and reflected back into Home Assistant,
  so the two stay in sync — press a button on the wall remote, HA updates immediately.
- All on a **single ESP32 board** with one CC1101 radio, doing both jobs at once.

## Why this exists

This remote's protocol isn't in [rtl_433](https://github.com/merbanan/rtl_433)'s decoder library and
isn't standard Pilight/RCSwitch — had to capture, reverse-engineer, and rebuild the bit layout from
scratch. Full writeup: [docs/protocol.md](docs/protocol.md).

The non-obvious part: **TX and RX need different demodulators.** ESPiLight (Pilight) TX is fine, but
its weak-signal RX demodulator garbles this protocol at any real distance — while `rtl_433_ESP`'s
demodulator decodes the same signal cleanly. Solution: run both gateways on one board, rtl_433 for
RX, Pilight-raw for TX. See [docs/protocol.md](docs/protocol.md#rx-tx-asymmetry) for the full story —
if your remote "works fine sending commands but never picks up the physical remote," check this first
before assuming it's a range/antenna problem.

## Hardware

- ESP32 dev board (esp32dev / any WROOM-32)
- CC1101 module (tested: E07-M1101D) with antenna
- Wiring — see [docs/wiring.md](docs/wiring.md)

## Repo layout

```
firmware/   OpenMQTTGateway custom PlatformIO env (prod_env.ini) + a small patch
            needed to expose raw pulse data from the rtl_433_ESP library over MQTT
bridge/     Python MQTT bridge: HA auto-discovery, command TX, remote-press RX/decode
docs/       protocol reverse-engineering writeup + wiring reference
```

## Quickstart

1. **Flash the ESP32** with OpenMQTTGateway using the `fan-rxtx` env in
   [firmware/prod_env.ini](firmware/prod_env.ini) — see that file's header comment for build steps,
   and apply [firmware/signalDecoder.patch](firmware/signalDecoder.patch) (needed once, after the
   `rtl_433_ESP` library is fetched by PlatformIO).
2. **Wire the CC1101** per [docs/wiring.md](docs/wiring.md).
3. **Run the bridge**: `cd bridge && cp .env.example .env` (fill in your MQTT broker/credentials),
   then `docker compose up -d`.
4. Home Assistant auto-discovers a `fan`, a `light`, and 3 `button` entities via MQTT Discovery.

## Adapting to a different remote/fan

The protocol constants in [bridge/fan_protocol.py](bridge/fan_protocol.py) (device ID, per-button
command bits) are specific to the DY1235 remote this was reverse-engineered from. If you have a
different fan remote, the *methodology* in [docs/protocol.md](docs/protocol.md) — capture raw pulses
via `rtl_433_ESP`'s `PUBLISH_UNPARSED`, find the sync pulse, decode mark-vs-gap per bit, diff repeated
presses to isolate the rolling counter — should get you there, but expect different bit widths/timing.

## License

MIT — see [LICENSE](LICENSE).
