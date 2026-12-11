#!/usr/bin/env python3
"""Sommer-test: åbner anlægget selv bypass, når sommer/vinter-grænsen (SWT) og set-pointet (RTS)
sættes ned? Anlægget bliver i normal drift (ingen service mode), så målingerne er live.

Forløb:
  1. Læser og gemmer SWT, RTS, F2I, F2O.
  2. Sætter trin 2 til trin 1's hastighed (F2I/F2O = F1I/F1O), SWT = 5 (laveste tilladte) og RTS = 18. Kræver udeluft over 6 °C.
  3. Venter (højst 30 min) på at bypass åbner: GBS bliver 1 eller GT4 stiger 3 °C.
     Ifølge vejledningen skifter anlægget til sommer, når udeluften i over 15 min er over SWT + SWD.
  4. Holder 6 min med åben bypass og gendanner så de fire værdier (læses tilbage og tjekkes).
  5. Måler live i 5 min bagefter.

SWT, RTS og F2I/F2O gemmes permanent i anlægget; derfor gendannes de altid i `finally`, også ved
Ctrl+C, SIGTERM og SIGHUP. Går det galt, står de rigtige værdier i loggen.

Broen skal være stoppet:  sudo systemctl stop genvex
Kør:                      python3 ~/summer_test.py        (log: ~/summer_test.log)
Bagefter:                 sudo systemctl start genvex
"""
import glob
import os
import signal
import subprocess
import sys
import time

import serial

TEST_SWT, TEST_RTS = 5, 18   # SWT: laveste værdi anlægget accepterer (0-4 giver ERR)
MAX_WAIT = 30 * 60      # højst så længe på, at bypass åbner
HOLD = 6 * 60           # så længe bypass holdes åben, når den er åbnet
POLL = 15
LOG = open(os.path.expanduser("~/summer_test.log"), "w", buffering=1)


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    LOG.write(line + "\n")


def _stop(sig, frame):
    raise SystemExit("stoppet af signal %d" % sig)


signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGHUP, _stop)

if subprocess.run(["systemctl", "is-active", "--quiet", "genvex"]).returncode == 0:
    sys.exit("Broen kører stadig. Stop den først: sudo systemctl stop genvex")
ports = glob.glob("/dev/serial/by-id/*STM32_Virtual_ComPort*")
if not ports:
    sys.exit("Fandt ikke anlæggets USB-port.")
port = serial.Serial(ports[0], 9600, timeout=1)
time.sleep(0.3)


def cmd(text):
    port.reset_input_buffer()
    port.write((text + "\r").encode())
    return port.readline().decode(errors="replace").strip()


def get(name):
    r = cmd("G " + name)
    try:
        return int(r)
    except ValueError:
        return None


def put(name, value):
    r = cmd("S %s %+06d" % (name, value))
    back = get(name)
    log("S %s %d -> %s (læst tilbage: %s)" % (name, value, r, back))
    return r == "OK" and back == value


def snap(label):
    v = {p: get(p) for p in ("SVC", "GBS", "GT3", "GT4", "GT8", "GRH", "GFI", "GFO", "SWT", "RTS")}
    log("%-9s " % label + " ".join("%s=%s" % kv for kv in v.items()))
    return v


base = snap("før")
for _ in range(3):
    time.sleep(5)
    base = snap("før")
orig = {p: get(p) for p in ("SWT", "SWD", "RTS", "F1I", "F1O", "F2I", "F2O")}
log("oprindelige værdier: " + " ".join("%s=%s" % kv for kv in orig.items()))
log("GENDAN MANUELT VED FEJL: " + "  ".join("S %s +%05d" % (p, orig[p]) for p in ("SWT", "RTS", "F2I", "F2O")
                                           if orig[p] is not None))
if None in orig.values() or None in (base["GT3"], base["GT4"], base["GT8"]):
    sys.exit("Kunne ikke læse alle værdier; stopper uden at ændre noget.")
if base["SVC"] != 0:
    sys.exit("SVC er ikke 0; stopper uden at ændre noget.")
if base["GBS"] != 0:
    sys.exit("GBS er allerede %s; stopper uden at ændre noget." % base["GBS"])
if base["GT8"] < TEST_SWT + orig["SWD"]:   # lig med = grænsetilfælde, prøves alligevel
    sys.exit("Udeluften (%s °C) er under SWT + SWD = %d; anlægget ville aldrig skifte til sommer."
             % (base["GT8"], TEST_SWT + orig["SWD"]))
if base["GT3"] <= TEST_RTS:
    sys.exit("Rummet (%s °C) er ikke over RTS %d; bypass ville ikke åbne." % (base["GT3"], TEST_RTS))
gt4_base = base["GT4"]

changed = []
result = "bypass åbnede ikke inden for %d min" % (MAX_WAIT // 60)
try:
    for name, val in (("F2I", orig["F1I"]), ("F2O", orig["F1O"]), ("SWT", TEST_SWT), ("RTS", TEST_RTS)):
        changed.append(name)           # før skrivningen, så den gendannes, selv om svaret var ERR
        if not put(name, val):
            raise RuntimeError("anlægget accepterede ikke %s %d" % (name, val))
    t0 = time.time()
    opened = None
    while True:
        el = time.time() - t0
        v = snap("%5ds" % el)
        if opened is None:
            if v["GBS"]:
                opened, result = time.time(), "GBS=%s efter %d s" % (v["GBS"], el)
            elif v["GT4"] is not None and v["GT4"] >= gt4_base + 3:
                opened, result = time.time(), "GT4 %s -> %s efter %d s (GBS stadig 0)" % (gt4_base, v["GT4"], el)
            if opened:
                log("BYPASS ÅBNET: " + result)
        if opened is not None and time.time() - opened >= HOLD:
            break
        if opened is None and el >= MAX_WAIT:
            log("GIVER OP: " + result)
            break
        time.sleep(POLL)
finally:
    bad = []
    for name in reversed(changed):
        if not any(put(name, orig[name]) for _ in range(3)):
            bad.append(name)
    if bad:
        log("!!! KUNNE IKKE GENDANNE %s. Skriv manuelt: %s" % (
            ", ".join(bad), "  ".join("S %s +%05d" % (p, orig[p]) for p in bad)))
    else:
        log("gendannet: " + " ".join("%s=%s" % (p, orig[p]) for p in reversed(changed)))

for i in range(20):   # 5 min live efter gendannelsen: lukker bypass igen?
    snap("efter %3ds" % (i * POLL))
    time.sleep(POLL)
log("RESULTAT: " + result)
log("FÆRDIG. Start broen igen: sudo systemctl start genvex")
