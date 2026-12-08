# Test 2: læs SVC/SFI/SFO straks efter strømsvigt, uden at skrive noget.
import glob, os, time, serial
L = open(os.path.expanduser("~/boot_read_f.log"), "w", buffering=1)
def log(*a): L.write(time.strftime("%H:%M:%S ") + " ".join(map(str, a)) + "\n")
def port(): p = glob.glob("/dev/serial/by-id/*STM*"); return p[0] if p else None
def readall():
    s = serial.Serial(port(), 9600, timeout=1); time.sleep(0.3)
    def c(t): s.reset_input_buffer(); s.write((t + "\r").encode()); return s.readline().decode().strip()
    r = {p: c("G " + p) for p in ["SVC", "F2I", "F2O", "F1I", "F3I", "GFI", "GRH", "GT3"]}; s.close(); return r
log("før", readall()); log("venter på strømsvigt")
while port(): time.sleep(0.2)
log("port væk")
while not port(): time.sleep(0.2)
log("port tilbage"); time.sleep(0.5)
log("efter opstart", readall()); time.sleep(10); log("efter 10 s", readall()); log("SLUT")
