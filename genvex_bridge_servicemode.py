#!/usr/bin/env python3
"""Genvex/Nilan CTS150 <-> Home Assistant bro via USB-serviceporten og MQTT.

Styring:  Auto (drejeknap) / 0 / 1 / 2 / 3 / 4
Auto   -> S SVC +00000 (anlægget følger drejeknappen)
0..4   -> S SVC +00001 + S SFI/SFO med samme procenter som anlæggets egne trin
"""

import glob
import json
import logging
import os
import signal
import sys
import threading
import time

import paho.mqtt.client as mqtt
import serial

# ---------------------------------------------------------------- indstillinger
# Læses fra miljøet (genvex.service: EnvironmentFile=~/genvex.env, chmod 600)
MQTT_HOST = os.environ.get("MQTT_HOST", "")          # IP på din Home Assistant
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_USER", "genvex")    # bruger oprettet i HA (Indstillinger > Personer)
MQTT_PASS = os.environ.get("MQTT_PASS", "")

POLL_SECONDS = 10
# Målt på anlægget 2026-12-07:
# - I service mode (SVC=1) er målingerne (GT3/GT4/GT8/GRH/GFI/GFO) et øjebliksbillede, taget når
#   SVC sættes til 1. "S SVC 0" lige efterfulgt af "S SVC 1" (~0,1 s med SVC=0) giver et nyt billede.
# - Ventilatorerne følger kun SFI/SFO, når værdien ÆNDRES. Samme værdi igen gør intet, så hastigheden
#   sættes altid ved først at skrive en værdi 1 % ved siden af (se Genvex._fan).
# - SVC/SFI/SFO nulstilles ved strømsvigt (RAM), så hyppige skrivninger slider ikke på anlægget.
REFRESH_SECONDS = 300           # nyt øjebliksbillede så ofte i manuel tilstand; giver et kort hop (~0,2-0,4 s), hvis trinnet afviger fra drejeknappen
FROST_LIMIT = 3                 # GT4 under denne værdi -> tilbage til Auto
FROST_HOLD_SECONDS = 30 * 60    # manuel styring spærret så længe efter frostsikring

# Procenter (ind, ud) pr. trin, aflæst fra anlægget: F1I-F4I og F1O-F4O
STEPS = {
    "0": (0, 0),
    "1": (32, 36),
    "2": (52, 59),
    "3": (77, 87),
    "4": (88, 100),
}
AUTO = "Auto (drejeknap)"
OPTIONS = [AUTO, "0", "1", "2", "3", "4"]

# ------------------------------------------------------------------- konstanter
BASE = "genvex"
DISCOVERY = "homeassistant"
AVAIL = f"{BASE}/status"
MODE_STATE = f"{BASE}/mode"
MODE_SET = f"{BASE}/mode/set"
DEVICE = {
    "identifiers": ["genvex_cts150"],
    "name": "Genvex",
    "manufacturer": "Nilan/Genvex",
    "model": "CTS150",
}

# (parameter, navn, enhed, device_class)
SENSORS = [
    ("GFI", "Trin indblæsning", None, None),
    ("GFO", "Trin udsugning", None, None),
    ("GT3", "Temperatur GT3", "°C", "temperature"),
    ("GT4", "Temperatur GT4", "°C", "temperature"),
    ("GT8", "Temperatur GT8", "°C", "temperature"),
    ("GRH", "Luftfugtighed", "%", "humidity"),
    ("ALR", "Alarmkode", None, None),
]

log = logging.getLogger("genvex")


# ------------------------------------------------------------------------ serial
class Genvex:
    def __init__(self):
        self.ser = None

    def _find_port(self):
        ports = sorted(glob.glob("/dev/serial/by-id/*STM*")) or sorted(glob.glob("/dev/ttyACM*"))
        return ports[0] if ports else None

    def open(self):
        port = self._find_port()
        if not port:
            raise IOError("Ingen USB-forbindelse til anlægget fundet")
        self.ser = serial.Serial(port, 9600, timeout=1)
        time.sleep(0.5)
        self.ser.reset_input_buffer()
        log.info("Forbundet til anlægget på %s", port)

    def close(self):
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None

    def cmd(self, text):
        """Send én kommando og returnér svaret som tekst (fx '+00021', 'OK', 'ERR')."""
        if self.ser is None:
            self.open()
        try:
            self.ser.reset_input_buffer()
            self.ser.write((text + "\r").encode("ascii"))
            reply = self.ser.readline().decode("ascii", "replace").strip()
        except (serial.SerialException, OSError):
            self.close()
            raise
        if not reply:
            raise IOError(f"Intet svar på '{text}'")
        return reply

    def get(self, param):
        reply = self.cmd(f"G {param}")
        try:
            return int(reply)
        except ValueError:
            log.warning("Uventet svar på G %s: %r", param, reply)
            return None

    def set(self, param, value):
        reply = self.cmd(f"S {param} +{int(value):05d}")
        if reply != "OK":
            log.warning("S %s %s gav %r", param, value, reply)
        return reply == "OK"

    def auto(self):
        return self.set("SVC", 0)

    def _fan(self, param, value):
        # Anlægget reagerer kun på en ændret værdi: skriv først 1 % ved siden af, så den rigtige.
        nudge = value + 1 if value < 100 else value - 1
        return self.set(param, nudge) and self.set(param, value)

    def manual(self, fan_in, fan_out):
        return self.set("SVC", 1) and self._fan("SFI", fan_in) and self._fan("SFO", fan_out)


# --------------------------------------------------------------------- broen
class Bridge:
    def __init__(self):
        self.dev = Genvex()
        self.lock = threading.Lock()
        self.wanted = AUTO          # det brugeren har valgt i HA
        self.dirty = True           # skal sendes til anlægget
        self.frost_until = 0.0
        self.next_refresh = 0.0
        self.stop = threading.Event()

        self.mq = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="genvex-bridge")
        self.mq.username_pw_set(MQTT_USER, MQTT_PASS)
        self.mq.will_set(AVAIL, "offline", retain=True)
        self.mq.on_connect = self.on_connect
        self.mq.on_message = self.on_message

    # ---- MQTT
    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code != 0:
            log.error("MQTT afvist: %s", reason_code)
            return
        log.info("Forbundet til MQTT")
        self.publish_discovery()
        client.subscribe(MODE_SET)
        client.publish(AVAIL, "online", retain=True)
        client.publish(MODE_STATE, self.wanted, retain=True)

    def on_message(self, client, userdata, msg):
        if msg.topic != MODE_SET or msg.retain:
            return
        value = msg.payload.decode("utf-8", "replace").strip()
        if value not in OPTIONS:
            log.warning("Ukendt valg: %r", value)
            return
        with self.lock:
            if value != AUTO and time.time() < self.frost_until:
                log.warning("Frostsikring aktiv, ignorerer %s", value)
                client.publish(MODE_STATE, self.wanted, retain=True)
                return
            self.wanted = value
            self.dirty = True
        log.info("Nyt valg fra HA: %s", value)

    def publish_discovery(self):
        def cfg(component, key, payload):
            payload.update({
                "unique_id": f"genvex_{key}",
                "availability_topic": AVAIL,
                "device": DEVICE,
            })
            self.mq.publish(f"{DISCOVERY}/{component}/genvex/{key}/config",
                            json.dumps(payload), retain=True)

        cfg("select", "mode", {
            "name": "Ventilation",
            "command_topic": MODE_SET,
            "state_topic": MODE_STATE,
            "options": OPTIONS,
            "icon": "mdi:fan",
        })
        for param, name, unit, dclass in SENSORS:
            p = {"name": name, "state_topic": f"{BASE}/{param.lower()}"}
            if unit:
                p["unit_of_measurement"] = unit
                p["state_class"] = "measurement"
            if dclass:
                p["device_class"] = dclass
            cfg("sensor", param.lower(), p)
        cfg("binary_sensor", "service", {
            "name": "Styret fra HA",
            "state_topic": f"{BASE}/service",
            "icon": "mdi:remote",
        })
        cfg("binary_sensor", "frost", {
            "name": "Frostsikring",
            "state_topic": f"{BASE}/frost",
            "device_class": "cold",
        })

    # ---- anlægget
    def apply(self, mode, quiet=False):
        if mode == AUTO:
            ok = self.dev.auto()
        else:
            ok = self.dev.manual(*STEPS[mode])
        if not ok or not quiet:
            log.info("Sendt til anlægget: %s (%s)", mode, "OK" if ok else "FEJL")
        return ok

    def poll(self):
        values = {}
        for param, *_ in SENSORS:
            values[param] = self.dev.get(param)
            if values[param] is not None:
                self.mq.publish(f"{BASE}/{param.lower()}", values[param], retain=True)
        svc = self.dev.get("SVC")
        if svc is not None:
            self.mq.publish(f"{BASE}/service", "ON" if svc else "OFF", retain=True)
        return values, svc

    def loop_once(self):
        with self.lock:
            mode = self.wanted
            refresh = mode != AUTO and not self.dirty and time.time() >= self.next_refresh

        if refresh:
            # Nyt øjebliksbillede af målingerne: SVC 0 og straks 1 igen, så hastigheden igen.
            if not (self.dev.set("SVC", 0) and self.apply(mode, quiet=True)):
                with self.lock:
                    self.dirty = True
            self.next_refresh = time.time() + REFRESH_SECONDS

        values, svc = self.poll()

        with self.lock:
            # Frostsikring
            gt4 = values.get("GT4")
            if self.wanted != AUTO and gt4 is not None and gt4 < FROST_LIMIT:
                log.warning("GT4 = %s under %s, skifter til Auto", gt4, FROST_LIMIT)
                self.wanted = AUTO
                self.dirty = True
                self.frost_until = time.time() + FROST_HOLD_SECONDS
            frost = time.time() < self.frost_until
            self.mq.publish(f"{BASE}/frost", "ON" if frost else "OFF", retain=True)

            # Anlægget er faldet ud af manuel (fx strømsvigt) -> send igen
            if self.wanted != AUTO and svc == 0 and not self.dirty:
                log.info("Service mode var slået fra, sender igen")
                self.dirty = True

            if self.dirty:
                mode = self.wanted
                if self.apply(mode):
                    self.dirty = False
                self.mq.publish(MODE_STATE, mode, retain=True)

    def run(self):
        self.mq.connect_async(MQTT_HOST, MQTT_PORT, keepalive=60)
        self.mq.loop_start()
        while not self.stop.is_set():
            try:
                self.loop_once()
            except Exception as e:
                log.error("Fejl mod anlægget: %s", e)
                self.dev.close()
                with self.lock:
                    self.dirty = True
            self.stop.wait(POLL_SECONDS)
        self.shutdown()

    def shutdown(self):
        log.info("Stopper, sætter anlægget tilbage til drejeknappen")
        try:
            self.dev.auto()
        except Exception as e:
            log.error("Kunne ikke sende Auto: %s", e)
        self.mq.publish(AVAIL, "offline", retain=True)
        time.sleep(0.5)
        self.mq.loop_stop()
        self.mq.disconnect()
        self.dev.close()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not MQTT_HOST or not MQTT_PASS:
        log.error("MQTT_HOST og MQTT_PASS skal sættes (se genvex.env.example)")
        return 1
    bridge = Bridge()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: bridge.stop.set())
    bridge.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
