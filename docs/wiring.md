# Wiring

CC1101 module (tested: E07-M1101D) to ESP32 dev board (esp32dev/WROOM-32):

| CC1101 pin | ESP32 pin |
|---|---|
| GND | GND |
| VCC | 3V3 |
| GDO0 | GPIO2 |
| CSN | GPIO5 |
| SCK | GPIO18 |
| MOSI | GPIO23 |
| MISO | GPIO19 |
| GDO2 | GPIO27 |

OpenMQTTGateway convention: **RX uses GDO2, TX uses GDO0** — hence `RF_RECEIVER_GPIO=27` /
`RF_EMITTER_GPIO=2` (Pilight) and `RF_MODULE_GDO0=2` / `RF_MODULE_GDO2=27` (rtl_433) in
[prod_env.ini](../firmware/prod_env.ini).

## Gotcha: GPIO2 is a strapping pin

GPIO2 is one of the ESP32's boot-mode strapping pins. With GDO0 wired to GPIO2, the board **won't
enter USB download mode** for flashing over serial — you'll need to physically disconnect the
GDO0→GPIO2 wire, hold BOOT, tap EN/RST, then reconnect after flashing. Normal running (not flashing)
is unaffected.

OTA flashing avoids this entirely if your OMG build has OTA enabled — worth setting up once so you
don't have to repeat the disconnect dance on every firmware update.

## ESP32-S3 note

If using an ESP32-S3 instead of an ESP32 WROOM board, GPIO23 doesn't exist on the S3 — you'll need a
different pin mapping for SCK/MISO/MOSI/CS/GDO0/GDO2. See the (unused/parked) `multi_receiver_s3` env
in `firmware/prod_env.ini` for a worked S3 pin set.
