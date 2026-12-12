#!/usr/bin/env python3
"""Genvex/Nilan CTS150 <-> Home Assistant bro via USB-serviceporten og MQTT.

Styring:  Auto (drejeknap) / 1 / 1.5 / 2 / 2.5 / 3 / 3.5 / 4
(Halve trin er midten mellem nabotrinnene, f.eks. 1.5 = 42/48 %; de findes kun i broen.)
(Intet 0: 0 % i F-værdierne stopper ikke ventilatorerne, de kører på inverterens minimum.
 Helt stop = drejeknappen på 0 eller sluk Shelly-stikket.)

Anlægget står altid i normal drift (SVC=0), så målingerne er friske og anlæggets egen
fugtstyring og afrimning kører. Et valg i HA skrives ind i drejeknappens trin (DIAL_STEP = 2):
  Auto -> de oprindelige procenter (ORIGINAL) på alle trin
  1..4 og halve trin -> valgt hastighed i F2I/F2O. Fugt-boost-trinnet (BOOST_STEP = 3) får den højeste af
          sin oprindelige hastighed og valget, så et boost aldrig bliver langsommere (kun ved 4).
          Trin 1 og 4 beholder deres oprindelige procenter.
Fugtstyringen skifter selv trin (2 -> 3 ved høj fugt, evt. -> 1 ved lav fugt) og kører så det
trins hastighed. Står drejeknappen ikke på 2, har valget i HA ingen virkning.

Natkøling (sommer), slås til i HA før en varm nat og fra af sig selv om morgenen. Med en starttid
(f.eks. 22:00) gør den intet før da (RTS 22, brugerens trin); slås den til inde i tidsrummet, starter
den med det samme:
  - Broen styrer bypass via set-pointet (RTS): i sommerdrift åbner anlægget selv bypass, når rummet
    (GT3) er over set-pointet. Det er Nilans beskrevne logik; den automatiske bypass er ikke set på
    dette anlæg endnu (se PROTOCOL.md).
  Tilstande, mindst 10 min mellem to skift (hvert skift gemmes permanent i anlægget). Målingerne er
  hele grader, så hver grænse har mindst 2 °C hysterese:
  - Køler: udeluften (GT8) er mindst 3 °C koldere end rummet (GT3), og rummet er over målet (efter
    et nået mål: mindst 2 °C over). RTS = målet (standard 19 °C), så anlægget åbner bypass, og
    broen kører køletrinnet (standard 3). Stopper, når udeluften ikke længere er koldere, eller
    målet er nået.
  - Hviler: udeluften er koldere end rummet, men der køles ikke (målet er nået, eller forskellen er
    lille). RTS = målet, så anlægget selv styrer bypass omkring målet; ventilatorerne på valget i HA.
  - Holder lukket: udeluften er lige så varm som rummet eller varmere. RTS = 30, så bypass forbliver
    lukket, og varmeveksleren køler den indblæste luft lidt med den kølige rumluft. Slipper, når
    udeluften er 2 °C koldere end rummet.
  - Normal: vinterdrift, frostsikring eller manglende målinger. RTS = det oprindelige set-point.
    Vinterdrift følger anlæggets egne grænser: under SWT - SWD (12 °C) og først sommer igen over
    SWT + SWD (14 °C).
  - Anlæggets sommer/vinter-grænse (SWT ± SWD, her 13 ± 1 °C) ændres ikke: under SWT - SWD står
    anlægget i vinterdrift, bypass er lukket, og der køles ikke.
  - RTS gendannes (ORIGINAL_RTS) ved slut, ved stop og ved start, som trin-procenterne.

Tidsboost: trin 4 (kun 4; trin 3 kører anlægget selv ved fugt) i en valgt tid (15-120 min), derefter tilbage til valget i HA.
Slutter af sig selv i broen, også uden HA, og fortsætter efter en genstart.

Hedebeskyttelse (sommer, slået fra som standard): er udeluften lige så varm som rummet eller
varmere, sætter broen RTS 30, så bypass forbliver lukket og veksleren køler den varme udeluft lidt
med rumluften ("Bypass lukket + trin 1" kører desuden trin 1, så der kommer mindre varm luft ind;
kun når valget er Auto). Slipper ved ude 2 °C under rummet. Natkølingen har forrang, når den er i
gang. Samme forudsætning som natkølingen: anlæggets automatiske bypass er ikke set endnu.

Trinnet, der køres, er det højeste af valget i HA, køletrinnet (mens der køles) og tidsboostet.

Målt på anlægget 2026-12-07/08 (se PROTOCOL.md):
- F-værdierne virker med det samme og GEMMES PERMANENT (overlever strømsvigt). Broen skriver
  derfor kun værdier, der afviger, og kun ved skift, og gendanner ORIGINAL ved Auto, ved stop
  og ved start.
- Fugtstyringen skifter selv til trin 3 ved høj fugt (HHL=3; set i HA-historikken).
"""

import datetime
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

# Natkøling
ORIGINAL_RTS = 22               # anlæggets set-point, aflæst 2026-12-08; anlægget accepterer 5-30
COOL_TARGET_DEFAULT = 19        # mål for rummet, °C
COOL_TARGET_MIN, COOL_TARGET_MAX = 16, 22
COOL_STEPS = ["2", "3", "3.5", "4"]
COOL_STEP_DEFAULT = "3"
COOL_ENDS = ["04:00", "05:00", "06:00", "07:00", "08:00", "09:00"]
COOL_END_DEFAULT = "07:00"
COOL_STARTS = ["Nu", "20:00", "21:00", "22:00", "23:00", "00:00"]   # før starttiden gør natkølingen intet
COOL_START_DEFAULT = "Nu"
COOL_START_DIFF = 3             # køl, når ude <= rum - 3
COOL_STOP_DIFF = 0              # stop, når ude >= rum - 0 (ikke længere koldere)
HOLD_RTS = 30                   # set-point, der holder bypass lukket, når ude er varmere end rum
HOLD_RELEASE_DIFF = 2           # slip "holder lukket", når ude <= rum - 2
COOL_RESTART_ABOVE = 2          # efter et nået mål køles der først igen, når rummet er målet + 2
COOL_MIN_SECONDS = 10 * 60      # mindst så længe mellem to skift i køletrinnet
# Tidsboost
TIMED_BOOST_STEP = "4"          # tidsboostets trin (trin 3 kører anlægget selv ved høj fugt)
BOOST_MINUTES = ["15", "30", "60", "120"]
BOOST_MINUTES_DEFAULT = "30"
# Hedebeskyttelse
HOT_OFF, HOT_HOLD, HOT_HOLD_1 = "Fra", "Bypass lukket", "Bypass lukket + trin 1"
HOT_MODES = [HOT_OFF, HOT_HOLD, HOT_HOLD_1]

STATE_FILE = os.path.expanduser("~/genvex_state.json")   # natkøling, tidsboost og hedebeskyttelse

STEPS = {str(k): v for k, v in ORIGINAL.items()}
# Halve trin: midten mellem nabotrinnene (ORIGINAL), rundet op
STEPS.update({"1.5": (42, 48), "2.5": (65, 73), "3.5": (83, 94)})
AUTO = "Auto (drejeknap)"
OPTIONS = [AUTO, "1", "1.5", "2", "2.5", "3", "3.5", "4"]

# ------------------------------------------------------------------- konstanter
BASE = "genvex"
DISCOVERY = "homeassistant"
AVAIL = f"{BASE}/status"
MODE_STATE = f"{BASE}/mode"
MODE_SET = f"{BASE}/mode/set"
COOL = f"{BASE}/nightcool"      # + /set, _target(/set), _step(/set), _end(/set), _start(/set), _status
BOOST = f"{BASE}/tboost"        # + /set, _step(/set), _minutes(/set), _until
HOT = f"{BASE}/hotday"          # + /set, _status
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


def next_time(hhmm):
    """Tidsstempel for næste gang klokken er hhmm (lokal tid)."""
    t = time.localtime()
    h, m = (int(x) for x in hhmm.split(":"))
    end = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, h, m, 0, 0, 0, -1))
    return end + 86400 if end <= time.time() else end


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
        self.values = {}            # seneste målinger
        self.diag = {}              # seneste indstillinger (rå tal)
        self.applied = None         # det trin-valg, der sidst er skrevet til anlægget
        self.rts_set = None         # det set-point, broen sidst har sikret (None = tjek ved start)

        # Natkøling
        self.cool_target = COOL_TARGET_DEFAULT
        self.cool_step = COOL_STEP_DEFAULT
        self.cool_end = COOL_END_DEFAULT
        self.cool_start = COOL_START_DEFAULT
        self.cool_until = 0.0       # 0 = fra; ellers slut-tidspunktet
        self.cool_from = 0.0        # starttidspunktet; før det gør natkølingen intet
        self.cool_phase = "normal"  # "cool" (køler), "rest" (hviler), "hold" (holder bypass lukket), "normal"
        self.cool_reached = False   # målet er nået i nat (så køles der først igen ved målet + 2)
        self.summer = None          # broens bud på anlæggets sommer/vinter-tilstand (None = ukendt)
        self.cool_changed = 0.0
        self.cool_note = ""         # forklaring, når natkølingen er afvist eller slået fra af en fejl

        # Tidsboost og hedebeskyttelse
        self.boost_step = TIMED_BOOST_STEP
        self.boost_minutes = BOOST_MINUTES_DEFAULT
        self.boost_until = 0.0      # 0 = intet boost
        self.hot_mode = HOT_OFF
        self.hot_phase = "normal"   # "hold" (holder bypass lukket) eller "normal"
        self.hot_changed = 0.0
        self.load_state()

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
        client.subscribe([(MODE_SET, 0), (f"{COOL}/set", 0), (f"{COOL}_target/set", 0),
                          (f"{COOL}_step/set", 0), (f"{COOL}_end/set", 0), (f"{COOL}_start/set", 0),
                          (f"{BOOST}/set", 0), (f"{BOOST}_minutes/set", 0),
                          (f"{HOT}/set", 0)])
        client.publish(AVAIL, "online", retain=True)
        client.publish(MODE_STATE, self.wanted, retain=True)
        with self.lock:
            self.publish_cool()
            self.publish_boost()
            self.publish_hot()

    def on_message(self, client, userdata, msg):
        if msg.retain:
            return
        value = msg.payload.decode("utf-8", "replace").strip()
        if msg.topic.startswith(COOL):
            with self.lock:
                self.on_cool_message(msg.topic, value)
                self.publish_cool()
            return
        if msg.topic.startswith(BOOST) or msg.topic.startswith(HOT):
            with self.lock:
                self.on_boost_hot_message(msg.topic, value)
                self.publish_boost()
                self.publish_hot()
            return
        if msg.topic != MODE_SET:
            return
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

    # ---- natkøling
    def load_state(self):
        try:
            with open(STATE_FILE) as f:
                st = json.load(f)
        except (OSError, ValueError):
            return
        if COOL_TARGET_MIN <= st.get("target", 0) <= COOL_TARGET_MAX:
            self.cool_target = int(st["target"])
        if st.get("step") in COOL_STEPS:
            self.cool_step = st["step"]
        if st.get("end") in COOL_ENDS:
            self.cool_end = st["end"]
        if st.get("start") in COOL_STARTS:
            self.cool_start = st["start"]
        if st.get("boost_minutes") in BOOST_MINUTES:
            self.boost_minutes = st["boost_minutes"]
        if st.get("boost_until", 0) > time.time():
            self.boost_until = float(st["boost_until"])
            log.info("Tidsboost fortsætter til %s", time.strftime("%H:%M", time.localtime(self.boost_until)))
        if st.get("hot") in HOT_MODES:
            self.hot_mode = st["hot"]
        if st.get("until", 0) > time.time():     # genstart midt om natten: fortsæt
            self.cool_until = float(st["until"])
            self.cool_from = float(st.get("from", 0))
            log.info("Natkøling fortsætter til %s", time.strftime("%H:%M", time.localtime(self.cool_until)))

    def save_state(self):
        st = {"target": self.cool_target, "step": self.cool_step, "end": self.cool_end,
              "start": self.cool_start, "until": self.cool_until, "from": self.cool_from,
              "boost_minutes": self.boost_minutes,
              "boost_until": self.boost_until, "hot": self.hot_mode}
        try:
            with open(STATE_FILE + ".tmp", "w") as f:
                json.dump(st, f)
            os.replace(STATE_FILE + ".tmp", STATE_FILE)
        except OSError as e:
            log.warning("Kunne ikke gemme %s: %s", STATE_FILE, e)

    def set_window(self):
        """Slut = næste gang klokken er sluttiden; start = starttiden før den (eller nu).
        Slås natkølingen til inde i tidsrummet (f.eks. kl. 1 med 22-07), er start allerede passeret."""
        self.cool_until = next_time(self.cool_end)
        if self.cool_start == "Nu":
            self.cool_from = time.time()
        else:
            (sh, sm), (eh, em) = (map(int, x.split(":")) for x in (self.cool_start, self.cool_end))
            span = ((eh * 60 + em) - (sh * 60 + sm)) % 1440
            self.cool_from = self.cool_until - span * 60

    def winter(self):
        """True, hvis anlægget står i vinterdrift. Samme grænser som anlægget: vinter under
        SWT - SWD, sommer over SWT + SWD, uændret imellem (anlæggets 15 min forsinkelse er udeladt)."""
        gt8, swt, swd = self.values.get("GT8"), self.diag.get("SWT"), self.diag.get("SWD")
        if None in (gt8, swt, swd):
            return self.summer is False
        if gt8 < swt - swd:
            self.summer = False
        elif gt8 > swt + swd or self.summer is None:
            self.summer = gt8 >= swt if self.summer is None else True
        return not self.summer

    def on_cool_message(self, topic, value):
        """Kaldes under self.lock."""
        if topic == f"{COOL}/set":
            if value == "ON" and not self.cool_until:
                if self.winter():
                    self.cool_note = "Ikke slået til: vinterdrift (ude %s °C)" % self.values.get("GT8")
                    log.warning("Natkøling afvist: %s", self.cool_note)
                    return
                self.set_window()
                self.cool_note = ""
                self.cool_reached = False
                log.info("Natkøling til, mål %d °C, trin %s, %s-%s", self.cool_target, self.cool_step,
                         time.strftime("%H:%M", time.localtime(self.cool_from)), self.cool_end)
            elif value == "OFF" and self.cool_until:
                self.cool_until = 0.0
                log.info("Natkøling fra")
        elif topic == f"{COOL}_target/set":
            try:
                v = int(round(float(value)))
            except ValueError:
                return
            self.cool_target = min(max(v, COOL_TARGET_MIN), COOL_TARGET_MAX)
        elif topic == f"{COOL}_step/set" and value in COOL_STEPS:
            self.cool_step = value
        elif topic == f"{COOL}_end/set" and value in COOL_ENDS:
            self.cool_end = value
            if self.cool_until:
                self.set_window()
        elif topic == f"{COOL}_start/set" and value in COOL_STARTS:
            self.cool_start = value
            if self.cool_until:
                self.set_window()
        else:
            return
        self.save_state()

    def cool_tick(self):
        """Vælger natkølingens tilstand (self.cool_phase) og returnerer status-teksten.
        Kaldes under self.lock."""
        now = time.time()
        if not self.cool_until:
            self.cool_phase = "normal"
            return self.cool_note or "Fra"
        if now < self.cool_from:
            self.cool_phase = "normal"
            return "Starter kl. %s" % time.strftime("%H:%M", time.localtime(self.cool_from))
        gt3, gt8 = self.values.get("GT3"), self.values.get("GT8")
        winter, frost = self.winter(), now < self.frost_until
        phase = self.cool_phase
        start_above = self.cool_target + (COOL_RESTART_ABOVE if self.cool_reached else 1)
        if None in (gt3, gt8) or winter or frost:
            want = "normal"
        elif gt8 >= gt3 or (phase == "hold" and gt8 > gt3 - HOLD_RELEASE_DIFF):
            want = "hold"
        elif phase == "cool" and gt3 > self.cool_target and gt8 < gt3 - COOL_STOP_DIFF:
            want = "cool"
        elif phase != "cool" and gt3 >= start_above and gt8 <= gt3 - COOL_START_DIFF:
            want = "cool"
        else:
            want = "rest"
        if want != phase and (winter or frost or now - self.cool_changed >= COOL_MIN_SECONDS):
            if phase == "cool" and gt3 is not None and gt3 <= self.cool_target:
                self.cool_reached = True
            self.cool_phase = want
            self.cool_changed = now
            log.info("Natkøling: %s -> %s (rum %s, ude %s, mål %d)", phase, want, gt3, gt8, self.cool_target)
        if self.cool_phase == "cool":
            return "Køler"
        if self.cool_phase == "hold":
            return "Holder bypass lukket (ude varmere end rum)"
        if None in (gt3, gt8):
            return "Venter på målinger"
        if frost:
            return "Pause: frostsikring"
        if winter:
            return "Pause: vinterdrift (ude under %d °C)" % (self.diag["SWT"] - self.diag["SWD"])
        if gt3 < start_above:
            return "Mål nået" if self.cool_reached or gt3 <= self.cool_target else "Venter: tæt på målet"
        if gt8 > gt3 - COOL_START_DIFF:
            return "Venter: ude ikke koldt nok"
        return "Venter"

    def cool_rts(self):
        """Det set-point, natkølingen vil have lige nu."""
        if not self.cool_until:
            return ORIGINAL_RTS
        return {"cool": self.cool_target, "rest": self.cool_target, "hold": HOLD_RTS}.get(
            self.cool_phase, ORIGINAL_RTS)

    def on_boost_hot_message(self, topic, value):
        """Tidsboost og hedebeskyttelse. Kaldes under self.lock."""
        now = time.time()
        if topic == f"{BOOST}/set":
            if value == "ON":
                if now < self.frost_until:
                    log.warning("Frostsikring aktiv, ignorerer tidsboost")
                    return
                self.boost_until = now + int(self.boost_minutes) * 60
                log.info("Tidsboost: trin %s i %s min", self.boost_step, self.boost_minutes)
            elif value == "OFF" and self.boost_until:
                self.boost_until = 0.0
                log.info("Tidsboost stoppet")
            else:
                return
        elif topic == f"{BOOST}_minutes/set" and value in BOOST_MINUTES:
            self.boost_minutes = value
        elif topic == f"{HOT}/set" and value in HOT_MODES:
            self.hot_mode = value
            log.info("Hedebeskyttelse: %s", value)
        else:
            return
        self.save_state()

    def hot_tick(self):
        """Hedebeskyttelsens tilstand (self.hot_phase) og status-tekst. Kaldes under self.lock,
        efter cool_tick. Natkølingen har forrang, når den er i gang."""
        now = time.time()
        if self.hot_mode == HOT_OFF:
            self.hot_phase = "normal"
            return "Fra"
        if self.cool_until and now >= self.cool_from:
            self.hot_phase = "normal"
            return "Natkølingen har overtaget"
        gt3, gt8 = self.values.get("GT3"), self.values.get("GT8")
        winter = self.winter()
        if None in (gt3, gt8) or winter:
            want = "normal"
        elif gt8 >= gt3 or (self.hot_phase == "hold" and gt8 > gt3 - HOLD_RELEASE_DIFF):
            want = "hold"
        else:
            want = "normal"
        if want != self.hot_phase and (winter or now - self.hot_changed >= COOL_MIN_SECONDS):
            log.info("Hedebeskyttelse: %s -> %s (rum %s, ude %s)", self.hot_phase, want, gt3, gt8)
            self.hot_phase = want
            self.hot_changed = now
        if self.hot_phase == "hold":
            return "Holder bypass lukket (ude varmere end rum)" + (" · trin 1" if self.hot_mode == HOT_HOLD_1 else "")
        if None in (gt3, gt8):
            return "Venter på målinger"
        if winter:
            return "Pause: vinterdrift"
        return "Venter: ude køligere end rum"

    def wanted_rts(self):
        """Set-pointet lige nu: natkølingens, ellers 30 mens hedebeskyttelsen holder lukket, ellers 22."""
        rts = self.cool_rts()
        if rts == ORIGINAL_RTS and self.hot_phase == "hold":
            return HOLD_RTS
        return rts

    def effective_mode(self):
        """Det trin-valg, der skal køre: det højeste af brugerens valg, køletrinnet (mens der køles)
        og tidsboostet. Hedebeskyttelsens trin 1 kun, når intet af det hæver trinnet, og valget er Auto."""
        rank = lambda m: 2 if m == AUTO else float(m)
        cands = [self.wanted]
        if self.cool_phase == "cool":
            cands.append(self.cool_step)
        if self.boost_until:
            cands.append(self.boost_step)
        best = max(cands, key=rank)         # ved lighed vinder brugerens valg (står først)
        if best == AUTO and self.hot_phase == "hold" and self.hot_mode == HOT_HOLD_1:
            return "1"
        return best

    def publish_boost(self):
        pub = self.mq.publish
        pub(BOOST, "ON" if self.boost_until else "OFF", retain=True)
        pub(f"{BOOST}_step", "", retain=True)       # ryd det tidligere trin-valg (fjernet 2026-12-11)
        pub(f"{BOOST}_minutes", self.boost_minutes, retain=True)
        until = (datetime.datetime.fromtimestamp(self.boost_until, datetime.timezone.utc).isoformat()
                 if self.boost_until else "None")
        pub(f"{BOOST}_until", until, retain=True)

    def publish_hot(self, status=None):
        self.mq.publish(HOT, self.hot_mode, retain=True)
        if status is not None:
            self.mq.publish(f"{HOT}_status", status, retain=True)

    def publish_cool(self, status=None):
        pub = self.mq.publish
        pub(COOL, "ON" if self.cool_until else "OFF", retain=True)
        pub(f"{COOL}_target", self.cool_target, retain=True)
        pub(f"{COOL}_step", self.cool_step, retain=True)
        pub(f"{COOL}_end", self.cool_end, retain=True)
        pub(f"{COOL}_start", self.cool_start, retain=True)
        if status is not None:
            pub(f"{COOL}_status", status, retain=True)

    def sync_rts(self, want):
        current = self.dev.get("RTS")
        if current == want:
            return True
        if current is None or not self.dev.set("RTS", want):
            return False
        ok = self.dev.get("RTS") == want
        log.info("Set-point %s -> %s (%s)", current, want, "OK" if ok else "FEJL")
        self.next_diag = 0.0
        return ok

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
        cfg("switch", "nightcool", {
            "name": "Natkøling",
            "command_topic": f"{COOL}/set",
            "state_topic": COOL,
            "icon": "mdi:weather-night",
        })
        cfg("number", "nightcool_target", {
            "name": "Natkøling mål",
            "command_topic": f"{COOL}_target/set",
            "state_topic": f"{COOL}_target",
            "min": COOL_TARGET_MIN, "max": COOL_TARGET_MAX, "step": 1,
            "unit_of_measurement": "°C",
            "device_class": "temperature",
            "entity_category": "config",
        })
        cfg("select", "nightcool_step", {
            "name": "Natkøling trin",
            "command_topic": f"{COOL}_step/set",
            "state_topic": f"{COOL}_step",
            "options": COOL_STEPS,
            "icon": "mdi:fan-chevron-up",
            "entity_category": "config",
        })
        cfg("select", "nightcool_end", {
            "name": "Natkøling slut",
            "command_topic": f"{COOL}_end/set",
            "state_topic": f"{COOL}_end",
            "options": COOL_ENDS,
            "icon": "mdi:clock-end",
            "entity_category": "config",
        })
        cfg("select", "nightcool_start", {
            "name": "Natkøling start",
            "command_topic": f"{COOL}_start/set",
            "state_topic": f"{COOL}_start",
            "options": COOL_STARTS,
            "icon": "mdi:clock-start",
            "entity_category": "config",
        })
        cfg("sensor", "nightcool_status", {
            "name": "Natkøling status",
            "state_topic": f"{COOL}_status",
            "icon": "mdi:weather-night",
        })
        cfg("switch", "tidsboost", {
            "name": "Tidsboost",
            "command_topic": f"{BOOST}/set",
            "state_topic": BOOST,
            "icon": "mdi:fan-plus",
        })
        # Trin-valget for tidsboost er fjernet (altid trin 4): tom config sletter entiteten i HA
        self.mq.publish(f"{DISCOVERY}/select/genvex/tidsboost_trin/config", "", retain=True)
        cfg("select", "tidsboost_minutter", {
            "name": "Tidsboost minutter",
            "command_topic": f"{BOOST}_minutes/set",
            "state_topic": f"{BOOST}_minutes",
            "options": BOOST_MINUTES,
            "icon": "mdi:timer-outline",
            "entity_category": "config",
        })
        cfg("sensor", "tidsboost_slut", {
            "name": "Tidsboost slut",
            "state_topic": f"{BOOST}_until",
            "device_class": "timestamp",
            "icon": "mdi:timer-sand",
        })
        cfg("select", "hedebeskyttelse", {
            "name": "Hedebeskyttelse",
            "command_topic": f"{HOT}/set",
            "state_topic": HOT,
            "options": HOT_MODES,
            "icon": "mdi:weather-sunny-alert",
        })
        cfg("sensor", "hedebeskyttelse_status", {
            "name": "Hedebeskyttelse status",
            "state_topic": f"{HOT}_status",
            "icon": "mdi:weather-sunny-alert",
        })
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
            self.diag[param] = value
            if param == "MBV":
                value = f"{value // 100}.{value % 100:02d}"
            self.mq.publish(f"{BASE}/{param.lower()}", value, retain=True)
        self.next_diag = time.time() + DIAG_SECONDS

    def loop_once(self):
        values, svc = self.poll()
        self.values = values
        if time.time() >= self.next_diag:
            self.poll_diagnostics()

        # Service mode bruges ikke længere (målingerne fryser i den); slå den fra, hvis den er sat.
        if svc == 1:
            log.info("Service mode var slået til, slår den fra")
            self.dev.set("SVC", 0)

        with self.lock:
            # Frostsikring
            gt4 = values.get("GT4")
            if self.effective_mode() != AUTO and gt4 is not None and gt4 < FROST_LIMIT:
                log.warning("GT4 = %s under %s, skifter til Auto", gt4, FROST_LIMIT)
                self.wanted = AUTO
                self.cool_phase = "normal"
                self.hot_phase = "normal"
                if self.boost_until:
                    self.boost_until = 0.0
                    self.save_state()
                    self.publish_boost()
                self.frost_until = time.time() + FROST_HOLD_SECONDS
            frost = time.time() < self.frost_until
            self.mq.publish(f"{BASE}/frost", "ON" if frost else "OFF", retain=True)

            # Natkøling: sluttid, tilstand, set-point. Afvises set-pointet, slås natkølingen fra,
            # før køletrinnet skrives.
            if self.cool_until and time.time() >= self.cool_until:
                log.info("Natkøling slut")
                self.cool_until = 0.0
                self.save_state()
            if self.boost_until and time.time() >= self.boost_until:
                log.info("Tidsboost slut")
                self.boost_until = 0.0
                self.save_state()
                self.publish_boost()
            status = self.cool_tick()
            hot_status = self.hot_tick()
            rts_want = self.wanted_rts()
            if rts_want != self.rts_set:
                if self.sync_rts(rts_want):
                    self.rts_set = rts_want
                elif self.cool_until:
                    self.cool_until = 0.0
                    self.cool_phase = "normal"
                    self.cool_note = status = "Fejl: anlægget afviste set-point %d" % rts_want
                    log.warning(self.cool_note)
                    self.save_state()
                else:
                    log.warning("Kunne ikke sætte set-point %d, prøver igen", rts_want)
            self.publish_cool(status)
            self.publish_hot(hot_status)

            mode = self.effective_mode()
            if self.dirty or mode != self.applied:
                if self.apply(mode):
                    self.dirty = False
                    self.applied = mode
                self.next_diag = 0.0    # vis de nye trin-procenter i HA ved næste runde
                self.mq.publish(MODE_STATE, self.wanted, retain=True)

            controlled = mode != AUTO and not self.dirty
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
                    self.rts_set = None
            self.stop.wait(POLL_SECONDS)
        self.shutdown()

    def shutdown(self):
        log.info("Stopper, gendanner anlæggets oprindelige trin-procenter")
        try:
            ok, written = self.dev.sync(ORIGINAL)
            log.info("Gendannet: %s, %d værdier skrevet", "OK" if ok else "FEJL", written)
            log.info("Set-point %s", "OK" if self.sync_rts(ORIGINAL_RTS) else "FEJL")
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
