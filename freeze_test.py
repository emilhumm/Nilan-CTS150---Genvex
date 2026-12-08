# Sæt trin 2 i 15 min, så Auto i 15 min; log hver måling broen sender.
import os, time, datetime, paho.mqtt.client as mqtt
TOPICS = ["gt3", "gt4", "gt8", "grh", "gfi", "gfo", "service"]
PHASES = [("2", 900), ("Auto (drejeknap)", 900)]
log = open(os.path.expanduser("~/freeze_test.log"), "w", buffering=1)
def on_message(c, u, m):
    log.write("%s %s %s\n" % (datetime.datetime.now().strftime("%H:%M:%S"), m.topic.split("/")[1], m.payload.decode()))
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="genvex-freezetest")
c.username_pw_set(os.environ["MQTT_USER"], os.environ["MQTT_PASS"])
c.on_message = on_message
c.connect(os.environ["MQTT_HOST"], int(os.environ.get("MQTT_PORT", "1883")))
c.loop_start()
for t in TOPICS:
    c.subscribe("genvex/" + t)
for mode, secs in PHASES:
    log.write("%s PHASE %s\n" % (datetime.datetime.now().strftime("%H:%M:%S"), mode))
    c.publish("genvex/mode/set", mode, qos=1).wait_for_publish(5)
    time.sleep(secs)
log.write("%s DONE\n" % datetime.datetime.now().strftime("%H:%M:%S"))
c.loop_stop(); c.disconnect()
