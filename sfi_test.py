# Test 1: huskes SFI/SFO, når SVC skiftes 1 -> 0 -> 1 uden at sende SFI/SFO igen?
import glob, time, serial
s = serial.Serial(glob.glob("/dev/serial/by-id/*STM*")[0], 9600, timeout=1); time.sleep(0.3)
def c(t): s.reset_input_buffer(); s.write((t + "\r").encode()); return s.readline().decode().strip()
def show(label): print(time.strftime("%H:%M:%S"), label, {p: c("G " + p) for p in ["SVC", "SFI", "SFO", "GFI"]}, flush=True)
show("start (bridge stoppet, Auto)")
print("S SVC 1 / SFI 77 / SFO 87 (trin 3):", c("S SVC +00001"), c("S SFI +00077"), c("S SFO +00087"))
show("trin 3 sat"); time.sleep(40); show("efter 40 s")
print("S SVC 0:", c("S SVC +00000")); show("SVC 0"); time.sleep(40); show("efter 40 s")
print("S SVC 1 (uden SFI/SFO):", c("S SVC +00001")); show("SVC 1 igen"); time.sleep(40); show("efter 40 s")
