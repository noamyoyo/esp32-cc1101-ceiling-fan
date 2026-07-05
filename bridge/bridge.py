#!/usr/bin/env python3
"""HA <-> ceiling-fan RF bridge.

Publishes MQTT Discovery configs (HA auto-creates entities), subscribes to their
command topics, builds the DY1235 RF frame with a rotating counter, and forwards
it to OpenMQTTGateway's Pilight raw TX. Also listens to OMG's rtl_433 raw output
and decodes physical-remote presses to keep HA state in sync (RX state-sync).

Config is entirely via environment variables — see ../README.md / .env.example.
"""
import json
import os
import re
import sys
import time
import threading

import paho.mqtt.client as mqtt

import fan_protocol as fp

# --- config (env-required; no secrets baked in) ---
BROKER = os.environ.get("MQTT_HOST")
PORT = int(os.environ.get("MQTT_PORT", "1883"))
USER = os.environ.get("MQTT_USER")
PASS = os.environ.get("MQTT_PASS")
GATEWAY = os.environ.get("OMG_GATEWAY_NAME", "OMG_Fan_CC1101")
OMG_TX = os.environ.get("OMG_TX_TOPIC", f"home/{GATEWAY}/commands/MQTTtoPilight")
OMG_RX = os.environ.get("OMG_RX_TOPIC", f"home/{GATEWAY}/RTL_433toMQTT")
FREQ = float(os.environ.get("TX_FREQ", "433.92"))
DISC = os.environ.get("DISCOVERY_PREFIX", "homeassistant")
CTR_FILE = os.environ.get("CTR_FILE", "/data/fan_ctr")

if not BROKER:
    sys.exit("MQTT_HOST is required (see .env.example)")

BASE = "fanbridge"
DEV = {"identifiers": ["ceiling_fan_rf"], "name": "Ceiling Fan",
       "manufacturer": "DY1235", "model": "433MHz RF (OMG bridge)"}

# color-temp presets in mireds -> button (warm=high mired, cool=low)
CT = {370: "WW", 250: "NW", 153: "DW"}
# reverse: 6-bit CMD (frame bits 25-30) -> button name
CMD_REV = {v: k for k, v in fp.CMD.items()}

_lock = threading.Lock()


def decode_rx(pulses_string):
    """Decode OMG rtl_433 pulsesString (c:idx;p:types@) -> set of button names.
    Uses relative mark>gap per bit (robust to weak-signal width jitter)."""
    m = re.search(r"c:([0-9]+);p:([\d,]+)@", pulses_string or "")
    if not m:
        return set()
    idx, types = m.group(1), [int(x) for x in m.group(2).split(",")]
    durs = [types[int(c)] for c in idx if c.isdigit() and int(c) < len(types)]
    # split into frames at each sync mark (>3000us)
    frames, cur = [], []
    for i in range(0, len(durs) - 1, 2):
        mark, gap = durs[i], durs[i + 1]
        if mark > 3000:
            if cur:
                frames.append(cur)
            cur = []
        else:
            cur.append((mark, gap))
    if cur:
        frames.append(cur)
    out = set()
    for f in frames:
        if len(f) != 41:
            continue
        b = "".join("1" if mk > gp else "0" for mk, gp in f)
        if b.startswith(fp.ID):
            name = CMD_REV.get(b[24:30])
            if name:
                out.add(name)
    return out


def load_ctr():
    try:
        return int(open(CTR_FILE).read().strip()) & 3
    except Exception:
        return 0


def save_ctr(v):
    try:
        os.makedirs(os.path.dirname(CTR_FILE), exist_ok=True)
        open(CTR_FILE, "w").write(str(v & 3))
    except Exception as e:
        print("ctr save fail:", e, flush=True)


ctr = load_ctr()


def tx(cli, button, hold=False):
    """Send a button. hold=True -> single counter, long burst (Fwd/Rev)."""
    global ctr
    with _lock:
        if hold:
            raw = fp.pilight_raw(button, ctr, repeats=50)
            cli.publish(OMG_TX, json.dumps({"raw": raw, "frequency": FREQ}))
            ctr = (ctr + 1) & 3
        else:
            for k in range(2):
                raw = fp.pilight_raw(button, (ctr + k) & 3, repeats=8)
                cli.publish(OMG_TX, json.dumps({"raw": raw, "frequency": FREQ}))
                time.sleep(0.5)
            ctr = (ctr + 2) & 3
        save_ctr(ctr)
    print(f"TX {button} hold={hold} ctr->{ctr}", flush=True)


# --- HA discovery ---
def discovery(cli):
    def pub(topic, payload):
        cli.publish(topic, json.dumps(payload), retain=True)

    pub(f"{DISC}/fan/ceiling_fan/config", {
        "name": None, "unique_id": "ceiling_fan", "device": DEV,
        "command_topic": f"{BASE}/fan/set", "state_topic": f"{BASE}/fan/state",
        "preset_mode_command_topic": f"{BASE}/fan/preset/set",
        "preset_mode_state_topic": f"{BASE}/fan/preset/state",
        "preset_modes": ["1", "2", "3", "4", "5", "6", "Sleep"],
    })
    pub(f"{DISC}/light/ceiling_light/config", {
        "name": "Light", "unique_id": "ceiling_light", "device": DEV,
        "command_topic": f"{BASE}/light/set", "state_topic": f"{BASE}/light/state",
        "color_temp_command_topic": f"{BASE}/light/ct/set",
        "color_temp_state_topic": f"{BASE}/light/ct/state",
        "supported_color_modes": ["color_temp"],
        "min_mireds": 153, "max_mireds": 370,
    })
    for uid, name, topic in [
        ("fan_reverse", "Reverse", f"{BASE}/btn/reverse"),
        ("fan_light_brightness_up", "Brightness Up", f"{BASE}/btn/bright_up"),
        ("fan_light_brightness_down", "Brightness Down", f"{BASE}/btn/bright_down"),
    ]:
        pub(f"{DISC}/button/{uid}/config", {
            "name": name, "unique_id": uid, "device": DEV, "command_topic": topic,
        })
    print("discovery published", flush=True)


SUBS = ["fan/set", "fan/preset/set", "light/set", "light/ct/set",
        "btn/reverse", "btn/bright_up", "btn/bright_down"]

last_speed = 3


_rx_last = {}  # button -> last-applied epoch (dedup rtl_433 repeats)


def apply_rx(cli, btn):
    """A physical-remote press was decoded -> update HA state to match."""
    global last_speed
    now = time.time()
    if now - _rx_last.get(btn, 0) < 1.5:
        return
    _rx_last[btn] = now
    print(f"RX remote: {btn}", flush=True)
    if btn.startswith("Speed"):
        n = btn[5:]
        last_speed = int(n)
        cli.publish(f"{BASE}/fan/state", "ON")
        cli.publish(f"{BASE}/fan/preset/state", n)
    elif btn == "FanOFF":
        cli.publish(f"{BASE}/fan/state", "OFF")
    elif btn == "Sleep":
        cli.publish(f"{BASE}/fan/state", "ON")
        cli.publish(f"{BASE}/fan/preset/state", "Sleep")
    elif btn == "LightON":
        cli.publish(f"{BASE}/light/state", "ON")
    elif btn == "LightOFF":
        cli.publish(f"{BASE}/light/state", "OFF")
    elif btn in ("WW", "NW", "DW"):
        mired = {v: k for k, v in CT.items()}[btn]
        cli.publish(f"{BASE}/light/state", "ON")
        cli.publish(f"{BASE}/light/ct/state", str(mired))
    # Bright+/-, FwdRev, timers: no persistent HA state to update


def on_connect(cli, u, flags, rc, prop=None):
    print("connected rc", rc, flush=True)
    discovery(cli)
    for s in SUBS:
        cli.subscribe(f"{BASE}/{s}")
    cli.subscribe(f"{OMG_RX}/#")  # rtl_433 raw output (physical remote)
    # seed states
    cli.publish(f"{BASE}/fan/state", "OFF")
    cli.publish(f"{BASE}/light/state", "OFF")


def on_message(cli, u, msg):
    global last_speed
    # --- RX: physical remote press via OMG rtl_433 ---
    if msg.topic.startswith(OMG_RX):
        try:
            d = json.loads(msg.payload.decode())
        except Exception:
            return
        for btn in decode_rx(d.get("pulsesString", "")):
            apply_rx(cli, btn)
        return
    t = msg.topic[len(BASE) + 1:]
    p = msg.payload.decode().strip()
    if t == "fan/set":
        if p == "ON":
            tx(cli, f"Speed{last_speed}")
            cli.publish(f"{BASE}/fan/state", "ON")
            cli.publish(f"{BASE}/fan/preset/state", str(last_speed))
        else:
            tx(cli, "FanOFF")
            cli.publish(f"{BASE}/fan/state", "OFF")
    elif t == "fan/preset/set":
        if p in ("1", "2", "3", "4", "5", "6"):
            last_speed = int(p)
            tx(cli, f"Speed{p}")
            cli.publish(f"{BASE}/fan/state", "ON")
            cli.publish(f"{BASE}/fan/preset/state", p)
        elif p == "Sleep":
            tx(cli, "Sleep")
            cli.publish(f"{BASE}/fan/preset/state", "Sleep")
            cli.publish(f"{BASE}/fan/state", "ON")
    elif t == "light/set":
        tx(cli, "LightON" if p == "ON" else "LightOFF")
        cli.publish(f"{BASE}/light/state", p)
    elif t == "light/ct/set":
        m = int(p)
        nearest = min(CT, key=lambda k: abs(k - m))
        tx(cli, CT[nearest])
        cli.publish(f"{BASE}/light/ct/state", str(nearest))
        cli.publish(f"{BASE}/light/state", "ON")
    elif t == "btn/reverse":
        tx(cli, "FwdRev", hold=True)
    elif t == "btn/bright_up":
        tx(cli, "Bright+")
    elif t == "btn/bright_down":
        tx(cli, "Bright-")


def main():
    cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="fan-bridge")
    if USER:
        cli.username_pw_set(USER, PASS)
    cli.on_connect = on_connect
    cli.on_message = on_message
    cli.connect(BROKER, PORT, 60)
    cli.loop_forever()


if __name__ == "__main__":
    main()
