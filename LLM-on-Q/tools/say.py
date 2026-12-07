"""Send an English command to the UNO Q over MQTT and watch what it does.

    python tools/say.py "type hi on the led matrix"
    python tools/say.py --stop
    UNOQ_HOST=192.168.1.50 python tools/say.py "blink three times"

Needs paho-mqtt (pip install paho-mqtt). Default host: $UNOQ_HOST or unoq.local.
"""
import argparse
import json
import os
import sys
import threading
import time

import paho.mqtt.client as mqtt

ap = argparse.ArgumentParser()
ap.add_argument("text", nargs="?", help="what to tell the robot, in English")
ap.add_argument("--stop", action="store_true", help="send the stop signal")
ap.add_argument("--host", default=os.environ.get("UNOQ_HOST", "unoq.local"))
ap.add_argument("--wait", type=float, default=60, help="seconds to wait for 'done'")
a = ap.parse_args()
if not a.text and not a.stop:
    ap.error("give a command, or --stop")

done = threading.Event()
result = {}


def on_message(c, u, msg):
    d = json.loads(msg.payload)
    t = time.strftime("%H:%M:%S")
    print(f"{t}  {d.get('state', ''):9} {d.get('msg', '')}"
          + (f"\n          >>> {d['reply']}" if d.get("reply") and d.get("state") == "done" else "")
          + (f"   plan: {' | '.join(d['plan'])}" if d.get("plan") else "")
          + (f"   [{d.get('path', '')} {d['ms'].get('plan', '')} ms]" if d.get("ms") else ""))
    if d.get("state") in ("done", "refused", "error") and d.get("text") == a.text.strip() if a.text else True:
        result.update(d)
        done.set()


try:
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
except AttributeError:
    c = mqtt.Client()
c.on_message = on_message
c.connect(a.host, 1883, 10)
c.subscribe("q/status")
c.loop_start()
time.sleep(0.3)
if a.stop:
    c.publish("q/stop", "stop")
else:
    c.publish("q/cmd", a.text)
    print(f"sent: {a.text!r}")
done.wait(a.wait if not a.stop else 2)
c.loop_stop()
sys.exit(0 if result.get("state") in ("done", None) else 1)
