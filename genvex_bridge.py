#!/usr/bin/env python3
"""Genvex/Nilan CTS150 <-> Home Assistant bro via USB-serviceporten og MQTT.

Styring:  Auto (drejeknap) / 1 / 2 / 3 / 4
(Intet 0: 0 % i F-værdierne stopper ikke ventilatorerne, de kører på inverterens minimum.
 Helt stop = drejeknappen på 0 eller sluk Shelly-stikket.)

Anlægget står altid i normal drift (SVC=0), så målingerne er friske og anlæggets egen
fugtstyring og afrimning kører. Et valg i HA skrives ind i drejeknappens trin (DIAL_STEP = 2):
  Auto -> de oprindelige procenter (ORIGINAL) på alle trin
  1..4 -> valgt hastighed i F2I/F2O. Fugt-boost-trinnet (BOOST_STEP = 3) får den højeste af
          sin oprindelige hastighed og valget, så et boost aldrig bliver langsommere (kun ved 4).
          Trin 1 og 4 beholder deres oprindelige procenter.
Fugtstyringen skifter selv trin (2 -> 3 ved høj fugt, evt. -> 1 ved lav fugt) og kører så det
trins hastighed. Står drejeknappen ikke på 2, har valget i HA ingen virkning.

Målt på anlægget 2026-12-07/08 (se PROTOCOL.md):
- F-værdierne virker med det samme og GEMMES PERMANENT (overlever strømsvigt). Broen skriver
  derfor kun værdier, der afviger, og kun ved skift, og gendanner ORIGINAL ved Auto, ved stop
  og ved start.
- Fugtstyringen skifter selv til trin 3 ved høj fugt (HHL=3; set i HA-historikken).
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

POLL_SECONDS = 5
FROST_LIMIT = 3                 # GT4 under denne værdi -> tilbage til Auto
FROST_HOLD_SECONDS = 30 * 60    # manuel styring spærret så længe efter frostsikring

# Anlæggets oprindelige procenter (ind, ud) pr. trin, aflæst 2026-12-07 og 2026-12-08
# (params_2026-12-08.txt). De skal altid kunne gendannes præcist; ret dem, hvis dit anlæg har andre.
ORIGINAL = {1: (32, 36), 2: (52, 59), 3: (77, 87), 4: (88, 100)}
DIAL_STEP = 2                   # drejeknappens faste position; valget i HA skrives her
BOOST_STEP = 3                  # fugtstyringens høj-fugt-trin (HHL=3); hæves kun, hvis valget er hurtigere

STEPS = {str(k): v for k, v in ORIGINAL.items()}
AUTO = "Auto (drejeknap)"
OPTIONS = [AUTO, "1", "2", "3", "4"]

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

# (parameter, navn, enhed, device_class). Placering ud fra Installer PC Tool's diagram og
# målingerne 2026-12-07/08: GT3+GRH = udsugningsluft fra rummene (20-22 °C), GT8 = udeluft
# (koldest: døgnmin 1 °C), GT4 = afkast efter varmeveksleren (døgnmin 3 °C; afrimningssensor).
SENSORS = [
    ("GFI", "Trin indblæsning", None, None),
    ("GFO", "Trin udsugning", None, None),
    ("GT3", "Temperatur udsugning (rum)", "°C", "temperature"),
    ("GT8", "Temperatur udeluft", "°C", "temperature"),
    ("GT4", "Temperatur afkast", "°C", "temperature"),
    ("GRH", "Luftfugtighed (udsugning)", "%", "humidity"),
    ("ALR", "Alarmkode", None, None),
    ("GBS", "Bypass", None, None),
]

# Indstillinger, kun læsning; navne fra Installer PC Tool. Læses hver time og efter hvert skift.
DIAGNOSTICS = [
    ("MBV", "Softwareversion", None),
    ("RTS", "Set-point", "°C"),
    ("LOT", "Low", None),
    ("FCP", "Filterrens (Cleaning)", None),
    ("F1I", "Trin 1 indblæsning", "%"), ("F2I", "Trin 2 indblæsning", "%"),
    ("F3I", "Trin 3 indblæsning", "%"), ("F4I", "Trin 4 indblæsning", "%"),
    ("F1O", "Trin 1 udsugning", "%"), ("F2O", "Trin 2 udsugning", "%"),
    ("F3O", "Trin 3 udsugning", "%"), ("F4O", "Trin 4 udsugning", "%"),
    ("DST", "Afrimning start T", "°C"),
    ("DTI", "Afrimning start time", None),
    ("DSP", "Afrimning stop T", "°C"),
    ("DMT", "Afrimning maximal time", None),
    ("DDT", "Afrimning delay time", None),
    ("DBS", "Afrimning bypass state", None),
    ("SWT", "Sommer/vinter switch", "°C"),
    ("SWD", "Sommer/vinter dead-band", None),
    ("LHL", "Low humidity trin", None),
    ("HHL", "Hi humidity trin", None),
    ("FL0", "FL0", None),
]
DIAG_SECONDS = 3600

log = logging.getLogger("genvex")


def target_table(mode):
    """Ønskede procenter {trin: (ind, ud)} for et valg i HA."""
    table = dict(ORIGINAL)
    if mode != AUTO:
        fan_in, fan_out = STEPS[mode]
        table[DIAL_STEP] = (fan_in, fan_out)
        # Fugt-boost må aldrig gøre det langsommere end valget.
        boost_in, boost_out = ORIGINAL[BOOST_STEP]
        table[BOOST_STEP] = (max(fan_in, boost_in), max(fan_out, boost_out))
    return table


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

    def sync(self, table):
        """Skriv kun de F-værdier, der afviger fra table, og kontrollér dem bagefter.
        Returnerer (ok, antal skrevne værdier)."""
        written = 0
        for step, (fan_in, fan_out) in table.items():
            for param, want in ((f"F{step}I", fan_in), (f"F{step}O", fan_out)):
                current = self.get(param)
                if current is None:
                    return False, written
                if current != want:
                    if not self.set(param, want):
                        return False, written
                    written += 1
                    if self.get(param) != want:
                        log.warning("%s blev ikke %s", param, want)
                        return False, written
        return True, written


# --------------------------------------------------------------------- broen
class Bridge:
    def __init__(self):
        self.dev = Genvex()
        self.lock = threading.Lock()
        self.wanted = AUTO          # det brugeren har valgt i HA
        self.dirty = True           # skal sendes til anlægget (også ved start: gendan ORIGINAL)
        self.frost_until = 0.0
        self.next_diag = 0.0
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
        for param, name, unit in DIAGNOSTICS:
            p = {"name": name, "state_topic": f"{BASE}/{param.lower()}",
                 "entity_category": "diagnostic"}
            if unit:
                p["unit_of_measurement"] = unit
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
    def apply(self, mode):
        ok, written = self.dev.sync(target_table(mode))
        log.info("Sendt til anlægget: %s (%s, %d værdier skrevet)", mode, "OK" if ok else "FEJL", written)
        return ok

    def poll(self):
        values = {}
        for param, *_ in SENSORS:
            values[param] = self.dev.get(param)
            if values[param] is not None:
                self.mq.publish(f"{BASE}/{param.lower()}", values[param], retain=True)
        return values, self.dev.get("SVC")

    def poll_diagnostics(self):
        for param, *_ in DIAGNOSTICS:
            value = self.dev.get(param)
            if value is None:
                continue
            if param == "MBV":
                value = f"{value // 100}.{value % 100:02d}"
            self.mq.publish(f"{BASE}/{param.lower()}", value, retain=True)
        self.next_diag = time.time() + DIAG_SECONDS

    def loop_once(self):
        values, svc = self.poll()
        if time.time() >= self.next_diag:
            self.poll_diagnostics()

        # Service mode bruges ikke længere (målingerne fryser i den); slå den fra, hvis den er sat.
        if svc == 1:
            log.info("Service mode var slået til, slår den fra")
            self.dev.set("SVC", 0)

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

            if self.dirty:
                mode = self.wanted
                if self.apply(mode):
                    self.dirty = False
                self.next_diag = 0.0    # vis de nye trin-procenter i HA ved næste runde
                self.mq.publish(MODE_STATE, mode, retain=True)

            controlled = self.wanted != AUTO and not self.dirty
            self.mq.publish(f"{BASE}/service", "ON" if controlled else "OFF", retain=True)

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
        log.info("Stopper, gendanner anlæggets oprindelige trin-procenter")
        try:
            ok, written = self.dev.sync(ORIGINAL)
            log.info("Gendannet: %s, %d værdier skrevet", "OK" if ok else "FEJL", written)
        except Exception as e:
            log.error("Kunne ikke gendanne: %s", e)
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
