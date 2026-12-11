#!/usr/bin/env python3
"""Bypass-test: åbn bypass-spjældet i manuel (service) mode i nogle minutter og se, om GT4 stiger.
Ventilatorerne kører trin 1's hastighed (F1I/F1O) imens.

Manuel mode (SVC/SFI/SFO/SBS) ligger i RAM og nulstilles ved strømsvigt; der skrives ikke til de
gemte indstillinger. SBS = bypass i manuel mode (PC Tool's "Manual mode"-panel), GBS = bypass-status.
Målingerne fryser i manuel mode, så GT4 læses live, lige efter at manuel mode er slået fra.

Broen skal være stoppet:  sudo systemctl stop genvex
Kør:                      python3 ~/bypass_test.py        (log: ~/bypass_test.log)
Bagefter:                 sudo systemctl start genvex
"""
import glob
import subprocess
import sys
import time

import serial

OPEN_SECONDS = 240
CONTROL = "--control" in sys.argv   # kontrol: samme forløb, men bypass forbliver lukket (SBS 0)
LOG = open(__import__("os").path.expanduser("~/bypass_test.log"), "w", buffering=1)


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    LOG.write(line + "\n")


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
    r = cmd("S %s +%05d" % (name, value))
    log("S %s %d -> %s" % (name, value, r))
    return r == "OK"


def snap(label):
    v = {p: get(p) for p in ("SVC", "SBS", "GBS", "GT3", "GT4", "GT8", "GFI", "GFO")}
    log("%-8s " % label + " ".join("%s=%s" % kv for kv in v.items()))
    return v


def fan(name, value):  # ventilatorerne følger kun SFI/SFO, når værdien ÆNDRES: skub 1 % og tilbage
    return put(name, value + 1 if value < 100 else value - 1) and put(name, value)


if CONTROL:
    log("KONTROL: bypass forbliver lukket")
    for _ in range(60):   # vent (højst 10 min) til GT4 er faldet til ro efter forrige test
        v = snap("venter")
        if v["GT4"] is not None and v["GT4"] <= 5:
            break
        time.sleep(10)
base = snap("før")
for _ in range(3):
    time.sleep(5)
    snap("før")
if base["SVC"] != 0:
    sys.exit("SVC er ikke 0 før testen; stopper uden at ændre noget.")
fin, fout = get("F1I"), get("F1O")   # trin 1's hastighed under testen (mindre kold luft ind)
if fin is None or fout is None:
    sys.exit("Kunne ikke læse trin 1's procenter; stopper uden at ændre noget.")
log("manuel mode på trin 1's hastighed: %s/%s %%" % (fin, fout))

opened = False
try:
    if not (put("SVC", 1) and fan("SFI", fin) and fan("SFO", fout)):
        raise RuntimeError("kunne ikke sætte manuel mode")
    snap("manuel")
    opened = True if CONTROL else put("SBS", 1)
    if not opened:
        raise RuntimeError("anlægget afviste S SBS 1")
    t0 = time.time()
    while time.time() - t0 < OPEN_SECONDS:
        time.sleep(30)
        snap(("lukket %3ds" if CONTROL else "åben %3ds") % (time.time() - t0))   # GT* er frosne her; GBS måske ikke
finally:
    put("SBS", 0)
    put("SVC", 0)
    log("manuel mode slået fra")

for i in range(36):   # 3 min live-målinger efter lukning
    snap("efter %3ds" % (i * 5))
    time.sleep(5)
log("FÆRDIG. Start broen igen: sudo systemctl start genvex")
