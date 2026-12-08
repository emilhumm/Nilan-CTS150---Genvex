import os, sys, paho.mqtt.client as mqtt
c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="genvex-test")
c.username_pw_set(os.environ["MQTT_USER"], os.environ["MQTT_PASS"])
c.connect(os.environ["MQTT_HOST"], int(os.environ.get("MQTT_PORT", "1883")))
c.loop_start()
c.publish("genvex/mode/set", sys.argv[1], qos=1).wait_for_publish(5)
c.loop_stop(); c.disconnect()
print("sendt:", sys.argv[1])
