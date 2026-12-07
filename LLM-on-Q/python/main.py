"""English commands over MQTT -> a local LLM picks skills -> the UNO Q does them.

Runs as an Arduino App Lab app (this file in the Linux container, sketch/ on the STM32), or on a laptop
for testing (no Bridge: console mode; set LLM_HOST / MQTT_HOST to the Q's address).

Needs two things running on the Q (see README.md):
    mosquitto   (MQTT broker, ports 1883 and 9001)
    llm-server  (llama.cpp, port 8080)

Topics:  q/cmd (English in)   q/stop (stop now)   q/status (JSON out)   q/online (retained 1/0)
"""
import json
import os
import queue
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import paho.mqtt.client as mqtt  # noqa: E402

import fastpath  # noqa: E402
import sanity  # noqa: E402
import skill_loader  # noqa: E402
from skill_api import Cancelled, hw  # noqa: E402

SKILLS_DIR = Path(os.environ.get("SKILLS_DIR", HERE.parent / "skills"))
T_CMD, T_STOP, T_STATUS, T_ONLINE = "q/cmd", "q/stop", "q/status", "q/online"
T_IP = "q/ip"        # retained: the board's address, so `mosquitto_sub -t q/ip` shows where to connect
MAX_TOKENS = 80


def find_host(port, override):
    """The board's own address as seen from the app container (its default gateway), or localhost."""
    if override:
        return override
    candidates = []
    try:
        for line in open("/proc/net/route").read().splitlines()[1:]:
            f = line.split()
            if f[1] == "00000000":  # default route
                g = bytes.fromhex(f[2])[::-1]
                candidates.append(".".join(str(b) for b in g))
    except Exception:
        pass
    candidates += ["host.docker.internal", "127.0.0.1"]
    for c in candidates:
        try:
            socket.create_connection((c, port), timeout=1).close()
            return c
        except Exception:
            continue
    return "127.0.0.1"


class Agent:
    def __init__(self):
        self.reg = skill_loader.load_skills(SKILLS_DIR)
        self.system = skill_loader.build_prompt(self.reg)
        self.grammar = skill_loader.build_grammar(self.reg)
        print(f"[agent] {len(self.reg)} skills: {', '.join(self.reg)}", flush=True)
        self.q, self.epoch, self.lock = queue.Queue(), 0, threading.Lock()
        self.stop_flag = False
        self.ip = os.environ.get("HOST_IP", "").strip()     # the board's address on the network (App Lab sets it)
        self.llm =f"http://{find_host(8080, os.environ.get('LLM_HOST'))}:8080"
        host = find_host(1883, os.environ.get("MQTT_HOST"))
        print(f"[agent] LLM {self.llm}   MQTT {host}:1883", flush=True)
        try:
            self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)   # paho 2.x
        except AttributeError:
            self.c = mqtt.Client()                                   # paho 1.x
        self.c.will_set(T_ONLINE, "0", retain=True)
        self.c.on_connect, self.c.on_message = self.on_connect, self.on_message
        self.c.connect_async(host, 1883, 30)
        self.c.loop_start()
        self.last = {"text": "", "reply": ""}
        self.last_steps, self.last_plan_view = None, []   # what "do that again" re-runs
        hw.on_note = lambda m: self.status("running", msg=m, quiet=True)
        hw.on_reply = self.set_reply
        self.q.put((self.epoch, "__warmup__"))
        threading.Thread(target=self.show_address, daemon=True).start()

    # ---------------------------------------------------------------- MQTT
    def on_connect(self, c, u, flags, rc):
        print(f"[mqtt] connected rc={rc}", flush=True)
        c.subscribe([(T_CMD, 0), (T_STOP, 0)])
        c.publish(T_ONLINE, "1", retain=True)
        if self.ip:
            c.publish(T_IP, self.ip, retain=True)

    def show_address(self):
        """Scroll the board's address across the LED matrix at startup (3 passes), like Step Navigator.
        The address changes on networks without static IPs, so it is also printed and published on q/ip."""
        try:
            if not self.ip:
                print("[agent] board address unknown (no HOST_IP)", flush=True)
                return
            print(f"[agent] connect to {self.ip}  (MQTT port 1883)", flush=True)
            if not hw.bridge:
                return
            time.sleep(5)                      # let the sketch finish starting
            for _ in range(3):
                hw.scroll(self.ip, delay=0.05)
        except Cancelled:
            pass                               # a command arrived: stop scrolling
        except Exception as e:                 # never let the display break the app
            print(f"[agent] could not show address: {e!r}", flush=True)

    def on_message(self, c, u, msg):
        text = msg.payload.decode(errors="replace").strip()
        if msg.topic == T_STOP:
            self.request_stop()
            self.status("done", text="stop", msg="stopped")
            return
        try:
            if text.startswith("{"):
                text = json.loads(text).get("text", "").strip()
        except ValueError:
            pass
        if not text:
            return
        print(f"[cmd] {text!r}", flush=True)
        if fastpath.is_stop(text):
            self.request_stop()
            self.status("done", text=text, msg="stopped", path="fast")
            return
        with self.lock:
            self.epoch += 1
            hw.cancel.set()                 # a new command interrupts the old one
            self.q.put((self.epoch, text))
        self.status("thinking", text=text)

    def status(self, state, text=None, plan=None, msg="", path=None, ms=None, quiet=False):
        if text is not None:
            self.last["text"] = text
        d = {"state": state, "text": self.last["text"], "msg": msg}
        if self.last["reply"]:
            d["reply"] = self.last["reply"]
        if plan is not None:
            d["plan"] = plan
        if path:
            d["path"] = path
        if ms is not None:
            d["ms"] = ms
        self.c.publish(T_STATUS, json.dumps(d))

    def set_reply(self, reply):
        self.last["reply"] = reply
        self.status("running", msg="answer")

    def request_stop(self):
        with self.lock:
            self.epoch += 1
            self.stop_flag = True
            hw.cancel.set()

    # ---------------------------------------------------------------- LLM
    def ask(self, text):
        body = {"messages": [{"role": "system", "content": self.system}, {"role": "user", "content": text}],
                "temperature": 0, "max_tokens": MAX_TOKENS, "cache_prompt": True, "grammar": self.grammar}
        req = urllib.request.Request(self.llm + "/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())["choices"][0]["message"]["content"].strip()

    # ---------------------------------------------------------------- the loop (runs in the App's user_loop)
    def step(self):
        if self.stop_flag:
            self.stop_flag = False
            hw.stop_all()
        try:
            epoch, text = self.q.get(timeout=0.2)
        except queue.Empty:
            return
        if text == "__warmup__":
            self.warm_up()
            return
        if epoch != self.epoch:
            return                           # superseded by a newer command or a stop
        hw.cancel.clear()
        try:
            self.handle(epoch, text)
        except Exception as e:
            print(f"[agent] error: {e!r}", flush=True)
            self.status("error", msg=str(e))
        finally:
            hw.stop_all()

    def warm_up(self):
        t0 = time.time()
        self.status("thinking", text="", msg="warming up the language model (first start takes ~30 s)")
        try:
            self.ask("print ready")
            self.status("done", text="", msg=f"ready ({time.time() - t0:.0f} s warm-up)")
        except Exception as e:
            self.status("error", text="", msg=f"language model not reachable at {self.llm}: {e}")

    def handle(self, epoch, text):
        t0 = time.time()
        self.last["reply"] = ""
        notes = []
        if fastpath.is_repeat(text):
            # "do that again": re-run the last plan as it was, no language model involved
            if not self.last_steps:
                self.status("refused", msg="nothing to repeat yet", path="fast")
                return
            steps, plan_view, path = list(self.last_steps), self.last_plan_view, "fast"
            t_llm = int((time.time() - t0) * 1000)
        else:
            lines = fastpath.match(text)
            path = "fast"
            if lines is None:
                path = "llm"
                out = self.ask(text)
                lines = [l for l in out.splitlines() if l.strip()]
            t_llm = int((time.time() - t0) * 1000)
            try:
                steps = [skill_loader.parse_step(l, self.reg) for l in lines]
            except ValueError as e:
                self.status("error", plan=lines, msg=f"could not understand the plan: {e}", path=path)
                return
            if path == "llm":
                steps, notes = sanity.fix(text, steps, self.reg)
                for n in notes:
                    print(f"[sanity] {n}", flush=True)
            plan_view = [n + "".join(f" {k}={v:g}" if isinstance(v, float) else f" {k}={v}" for k, v in kw.items())
                         for n, kw in steps] if path == "llm" else lines
            if steps and steps[0][0] == "cannot_do":
                self.status("refused", plan=lines, msg=steps[0][1]["reason"], path=path, ms={"plan": t_llm})
                return
            self.last_steps, self.last_plan_view = list(steps), plan_view
        self.status("running", plan=plan_view, path=path, ms={"plan": t_llm},
                    msg=f"{len(steps)} step(s)" + ("; corrected: " + "; ".join(notes) if notes else ""))
        try:
            for name, kwargs in steps:
                if epoch != self.epoch:
                    raise Cancelled()
                if name == "stop":
                    break
                if name == "cannot_do":
                    continue
                self.reg[name].fn(**kwargs)
        except Cancelled:
            self.status("done", plan=plan_view, msg="interrupted", path=path)
            return
        self.status("done", plan=plan_view, path=path, ms={"plan": t_llm, "total": int((time.time() - t0) * 1000)},
                    msg="done")


def main():
    agent = Agent()
    if hw.bridge:
        hw.app.run(user_loop=agent.step)     # blocks; calls step() over and over
    else:
        while True:
            agent.step()


if __name__ == "__main__":
    main()
