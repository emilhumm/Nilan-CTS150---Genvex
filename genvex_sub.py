import os, sys, time, paho.mqtt.client as mqtt
def on_message(c, u, m):
    if m.retain: return
    print(time.strftime("%H:%M:%S"), m.topic, m.payload.decode(), flush=True)
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="genvex-sub")
c.username_pw_set(os.environ["MQTT_USER"], os.environ["MQTT_PASS"])
c.on_message = on_message
c.connect(os.environ["MQTT_HOST"], int(os.environ.get("MQTT_PORT", "1883")))
c.subscribe("genvex/#")
c.loop_start(); time.sleep(float(sys.argv[1])); c.loop_stop()
