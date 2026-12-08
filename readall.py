"""Læs alle 37 kendte parametre fra anlægget og skriv dem som "PARAM VÆRDI".

Kun læsning (G-kommandoer); der skrives intet til anlægget. Broen skal være stoppet, fordi
scriptet bruger porten direkte:

    sudo systemctl stop genvex
    python3 readall.py                 # til skærmen
    python3 readall.py params.txt      # også til en fil
    sudo systemctl start genvex

Betydningen af parametrene står i PROTOCOL.md.
"""
import glob
import sys
import time

import serial

PARAMS = ("ALR MBV FL0 F1I F2I F3I F4I F1O F2O F3O F4O SWT SWD DST DTI DSP DMT DDT RTS FCP "
          "DBS LOT LHL HHL GFI GFO GT3 GT4 GT8 GBS GRH SVC SFO SFI SBS IFS OFS").split()

ports = glob.glob("/dev/serial/by-id/*STM32_Virtual_ComPort*")
if not ports:
    sys.exit("Fandt ikke anlæggets USB-port. Er kablet i, og er anlægget tændt?")

port = serial.Serial(ports[0], 9600, timeout=1)
time.sleep(0.3)


def read(name):
    port.reset_input_buffer()
    port.write(("G %s\r" % name).encode())
    return port.readline().decode().strip()


lines = [time.strftime("%Y-%m-%d %H:%M:%S")] + ["%s %s" % (p, read(p)) for p in PARAMS]
print("\n".join(lines))
if len(sys.argv) > 1:
    with open(sys.argv[1], "w") as f:
        f.write("\n".join(lines) + "\n")
