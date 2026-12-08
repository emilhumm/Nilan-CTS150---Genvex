# Hvor længe skal SVC=0 vare, før målingerne opdateres? Bruger strømsvigt til at få tydeligt forkerte opstartsværdier.
import glob, os, time, serial
LOG = open(os.path.expanduser("~/refresh_test.log"), "w", buffering=1)
T0 = time.time()
def log(*a): LOG.write("%7.1f %s %s\n" % (time.time() - T0, time.strftime("%H:%M:%S"), " ".join(str(x) for x in a)))
def port(): p = glob.glob("/dev/serial/by-id/*STM*"); return p[0] if p else None
def cmd(s, t):
    s.reset_input_buffer(); s.write((t + "\r").encode()); return s.readline().decode(errors="replace").strip()
P = ["GRH", "GT3", "GT4", "GT8", "GFI", "GFO", "SVC"]
def read(s): return {p: cmd(s, "G " + p) for p in P}
def manual(s): return [cmd(s, "S SVC +00001"), cmd(s, "S SFI +00052"), cmd(s, "S SFO +00059")]

s = serial.Serial(port(), 9600, timeout=1); time.sleep(0.5)
log("BASELINE Auto", read(s)); s.close()
log("Venter på strømsvigt (port forsvinder) ...")
while port(): time.sleep(0.2)
log("Port væk")
while not port(): time.sleep(0.2)
log("Port tilbage")
time.sleep(0.5)
s = serial.Serial(port(), 9600, timeout=1)
try:
    log("SÆT SERVICE trin 2", manual(s))
    end = time.time() + 60
    while time.time() < end:
        log("service", read(s)); time.sleep(5)
    frozen = read(s); log("FROSSET", frozen)
    log("SÆT AUTO", cmd(s, "S SVC +00000"))
    t = time.time(); changed = None
    while time.time() - t < 90:
        v = read(s)
        diff = {k: (frozen[k], v[k]) for k in ("GRH", "GT3", "GFI", "GFO") if v[k] != frozen[k]}
        log("auto %.1fs" % (time.time() - t), v)
        if diff and changed is None:
            changed = time.time() - t; log("OPDATERET efter %.1f s" % changed, diff)
        if changed is not None and time.time() - t > changed + 10: break
    log("SÆT SERVICE trin 2 igen", manual(s))
    end = time.time() + 30
    while time.time() < end:
        log("service", read(s)); time.sleep(5)
finally:
    log("SLUT: AUTO", cmd(s, "S SVC +00000"))
    s.close()
