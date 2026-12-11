#!/usr/bin/env python3
"""Find laveste og højeste værdi, anlægget accepterer (S -> OK), for hver skrivbar indstilling.
Halverer intervallet på hver side af den nuværende værdi og gendanner værdien bagefter.
Springer over: IFS/OFS (rør dem ikke), SVC/SFI/SFO/SBS (service mode), FCP/FL0 (filter, ukendt).
Broen skal være stoppet. Log: ~/limits_probe.log
"""
import glob
import os
import subprocess
import sys
import time

import serial

PARAMS = ["RTS", "LOT", "DST", "DTI", "DSP", "DMT", "DDT", "DBS", "SWT", "SWD", "LHL", "HHL", "F4I", "F4O"]
LO, HI = -99999, 99999
LOG = open(os.path.expanduser("~/limits_probe.log"), "w", buffering=1)


def log(msg):
    print(msg, flush=True)
    LOG.write(msg + "\n")


if subprocess.run(["systemctl", "is-active", "--quiet", "genvex"]).returncode == 0:
    sys.exit("Broen kører stadig.")
port = serial.Serial(glob.glob("/dev/serial/by-id/*STM32_Virtual_ComPort*")[0], 9600, timeout=1)
time.sleep(0.3)


def cmd(t):
    port.reset_input_buffer()
    port.write((t + "\r").encode())
    return port.readline().decode(errors="replace").strip()


def get(p):
    try:
        return int(cmd("G " + p))
    except ValueError:
        return None


def ok(p, v):
    """Skriv v; True hvis OK og læst tilbage som v."""
    return cmd("S %s %+06d" % (p, v)) == "OK" and get(p) == v


def restore(p, v):
    for _ in range(3):
        if ok(p, v):
            return True
    return False


orig = {p: get(p) for p in PARAMS}
log("oprindelige: " + " ".join("%s=%s" % kv for kv in orig.items()))
log("GENDAN MANUELT VED FEJL: " + "  ".join("S %s %+06d" % (p, v) for p, v in orig.items() if v is not None))
if None in orig.values():
    sys.exit("Kunne ikke læse alle værdier.")

results = {}
try:
    for p in PARAMS:
        cur = orig[p]
        n = 0
        # laveste: good = cur, bad = LO - 1
        good, bad = cur, LO - 1
        while good - bad > 1:
            mid = (good + bad) // 2
            n += 1
            if ok(p, mid):
                good = mid
            else:
                bad = mid
        lo = good
        # højeste: good = cur, bad = HI + 1
        good, bad = cur, HI + 1
        while bad - good > 1:
            mid = (good + bad) // 2
            n += 1
            if ok(p, mid):
                good = mid
            else:
                bad = mid
        hi = good
        back = restore(p, cur)
        # stikprøve: midt i intervallet og lige uden for
        results[p] = (lo, hi)
        log("%-4s %6d .. %-6d (nu %d, %d forsøg, gendannet %s)" % (p, lo, hi, cur, n, "OK" if back else "FEJL!"))
        if not back:
            raise RuntimeError("kunne ikke gendanne " + p)
finally:
    bad = [p for p in PARAMS if get(p) != orig[p] and not restore(p, orig[p])]
    if bad:
        log("!!! IKKE GENDANNET: " + " ".join("S %s %+06d" % (p, orig[p]) for p in bad))
    else:
        log("alle gendannet og kontrolleret: " + " ".join("%s=%s" % (p, get(p)) for p in PARAMS))
