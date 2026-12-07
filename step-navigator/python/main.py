"""Step Navigator: IMU -> neural step counter -> behavior-cloned directions.

Modes (chosen in the web UI):
  idle         not counting (live IMU view only)
  counting     live step count
  rec_steps    log raw IMU to data/steps/*.csv (for training the step CNN)
  rec_demo     expert walks a route and taps L/R/stairs/arrived (data/demos/*.json)
  navigate     policy gives instructions toward the chosen destination
"""
import io, json, os, threading, time, zipfile
from collections import deque
from fastapi import Body, Response
from fastapi.responses import JSONResponse
from arduino.app_utils import App, Bridge
from arduino.app_bricks.web_ui import WebUI

from ahrs import Mahony
from stepnet import StepNet, StreamCounter
from terrainnet import TerrainNet
import matrix_text
from policy import Policy, Tracker, Debounce, CLASSES

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
for sub in ("steps", "demos"):
    os.makedirs(os.path.join(DATA, sub), exist_ok=True)

lock = threading.Lock()


def maybe(cls, name):
    p = os.path.join(HERE, "models", name)
    return cls(p) if os.path.exists(p) else None


stepnet = maybe(StepNet, "stepnet.npz")
policy = maybe(Policy, "policy.npz")
terrain_model = maybe(TerrainNet, "terrainnet.npz")
SCALE_OK = stepnet is not None


class Engine:
    def __init__(self):
        self.reset("idle")
        self.live = deque(maxlen=150)   # last 3 s of raw samples for the live view
        self.last_ms = None
        self.n_samples = 0

    def reset(self, mode, dest=None, hold=0, hold_counts=None):
        self.mode = mode
        self.held = hold            # last run's count, shown while idle
        self.held_counts = hold_counts or [0, 0, 0]
        self.terrain = 0            # marker for recordings: 0 flat, 1 up, 2 down
        self.dest = dest
        self.counter = StreamCounter(stepnet, terrain_model) if stepnet else None
        self.ahrs = Mahony()
        self.yaws = []             # yaw per sample, aligned with counter indices
        self.ticks, self.marks = [], []
        self.raw = []
        self.tracker = None
        self.debounce = Debounce()
        self.instruction = "straight"
        self.probs = {}
        if mode == "navigate" and policy and dest in policy.dests:
            self.tracker = Tracker(policy.dests.index(dest), len(policy.dests))
        self.t0 = time.time()

    @property
    def steps(self):
        if self.mode == "idle":
            return self.held
        return self.counter.steps if self.counter else 0

    def push(self, ax, ay, az, gx, gy, gz, t_ms):
        with lock:
            dt = 0.02 if self.last_ms is None else max(0.001, (t_ms - self.last_ms) / 1000)
            self.last_ms = t_ms
            self.n_samples += 1
            self.live.append((ax, ay, az, gx, gy, gz))
            self.ahrs.update((ax, ay, az), (gx, gy, gz), dt)
            self.yaws.append(self.ahrs.yaw)
            if self.mode in ("rec_steps", "rec_demo"):
                self.raw.append((t_ms, ax, ay, az, gx, gy, gz, self.terrain))
            if not self.counter or self.mode in ("idle", "labeling"):
                return          # only count during an active run
            for a, _terr in self.counter.push((ax, ay, az, gx, gy, gz)):
                yaw = self.yaws[min(a, len(self.yaws) - 1)]
                self.on_stride(yaw)

    def on_stride(self, yaw):
        steps = self.steps
        tick = {"steps": steps, "yaw": yaw}
        if self.mode in ("rec_demo", "navigate"):
            self.ticks.append(tick)
        if self.mode == "navigate" and self.tracker and policy:
            p = policy.probs(self.tracker.update(steps, yaw))
            self.probs = {c: round(float(v), 3) for c, v in zip(CLASSES, p)}
            self.instruction = self.debounce.update(CLASSES[int(p.argmax())])
            tick["shown"] = self.instruction      # what the policy told the user (for DAgger)

    def set_terrain(self, t):
        with lock:
            self.terrain = t

    def counts(self):
        """[flat, stairs up, stairs down] steps for the current (or last) run."""
        if self.mode == "idle" or not self.counter:
            return list(self.held_counts)
        spe = self.counter.net.steps_per_event
        return [c * spe for c in self.counter.terrain_counts]

    def mark(self, action):
        with lock:
            # "sample" lets rebuild_demos.py re-derive the step count with a better model later
            m = {"steps": self.steps, "action": action, "sample": len(self.raw)}
            if self.mode == "navigate":
                m["shown"] = self.instruction     # a correction: what it showed vs what it should have
            self.marks.append(m)

    def save(self, info=None):
        info = info or {}
        with lock:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            if self.mode in ("rec_steps", "labeling") and self.raw:
                base = os.path.join(DATA, "steps", stamp)
                with open(base + ".csv", "w") as f:
                    f.write("t_ms,ax,ay,az,gx,gy,gz,terrain\n")
                    f.writelines(",".join(f"{v:.4f}" for v in r[:7]) + f",{int(r[7])}\n" for r in self.raw)
                json.dump({"true_steps": info.get("true_steps"),          # flat-ground steps
                           "stairs_down": info.get("stairs_down", 0),
                           "stairs_up": info.get("stairs_up", 0),
                           "terrain_marked": True,
                           "counted": self.steps}, open(base + ".json", "w"))
                return base + ".csv"
            if self.mode == "rec_demo" and (self.ticks or self.raw or self.marks):
                base = os.path.join(DATA, "demos", f"{self.dest}-{stamp}")
                with open(base + ".csv", "w") as f:
                    f.write("t_ms,ax,ay,az,gx,gy,gz,terrain\n")
                    f.writelines(",".join(f"{v:.4f}" for v in r[:7]) + f",{int(r[7])}\n" for r in self.raw)
                json.dump({"destination": self.dest, "ticks": self.ticks, "marks": self.marks,
                           "raw_csv": os.path.basename(base) + ".csv"}, open(base + ".json", "w"))
                return base + ".json"
            if self.mode == "navigate" and self.marks and self.ticks:
                # DAgger session: policy-driven run + the user's corrections
                base = os.path.join(DATA, "demos", f"{self.dest}-nav-{stamp}")
                json.dump({"destination": self.dest, "source": "navigate", "ticks": self.ticks,
                           "marks": self.marks}, open(base + ".json", "w"))
                return base + ".json"
        return None


eng = Engine()
Bridge.provide("imu", eng.push)

ui = WebUI()


def api_state():
    with lock:
        return {
            "mode": eng.mode, "dest": eng.dest, "steps": eng.steps,
            "instruction": eng.instruction, "probs": eng.probs,
            "destinations": policy.dests if policy else [],
            "have_stepnet": stepnet is not None, "have_policy": policy is not None,
            "samples": eng.n_samples,
            "marks": len(eng.marks),
            "terrain": eng.terrain, "counts": eng.counts(), "ticks": len(eng.ticks),
            "last_mark": eng.marks[-1] if eng.marks else None,
            "have_terrain": bool(terrain_model or (stepnet and stepnet.has_terrain)),
            "n_step_recs": len([f for f in os.listdir(os.path.join(DATA, "steps")) if f.endswith(".csv")]),
            "n_demos": len([f for f in os.listdir(os.path.join(DATA, "demos")) if f.endswith(".json")]),
            "pmax": round(eng.counter.pmax, 2) if eng.counter and eng.mode != "idle" else 0,
        }


def api_start(data: dict = Body(default=None)):
    data = data or {}
    if eng.mode == "labeling":
        return JSONResponse({"error": "Save or discard the finished recording first."}, status_code=409)
    if data.get("mode") in ("rec_demo", "navigate") and not (data.get("dest") or "").strip():
        return JSONResponse({"error": "Type a destination first."}, status_code=400)
    eng.reset(data.get("mode", "idle"), (data.get("dest") or "").strip() or None)
    return {"ok": True}


def api_stop(data: dict = Body(default=None)):
    if eng.mode == "rec_steps" and eng.raw:
        # Freeze the recording; it is only written once the user labels it (api_save)
        eng.mode = "labeling"
        return {"pending": True}
    counting = eng.mode == "counting"
    hold, hc = (eng.steps, eng.counts()) if counting else (0, None)
    was_demo = eng.mode in ("rec_demo", "navigate")
    was_nav = eng.mode == "navigate"
    ticks, marks = len(eng.ticks), len(eng.marks)
    path = eng.save()
    eng.reset("idle", hold=hold, hold_counts=hc)
    out = {"saved": path}
    if was_demo:
        out["ticks"], out["marks"] = ticks, marks
        if was_nav:
            out["nav"] = True
            if not path:
                out["warning"] = "No corrections tapped, so nothing was saved."
        elif not path:
            out["warning"] = "Nothing was recorded."
        elif ticks == 0:
            out["warning"] = ("Saved, but no steps were detected during this demo. The raw IMU was kept, so it can "
                              "be rebuilt with a better step model (training/rebuild_demos.py).")
        elif marks == 0:
            out["warning"] = "Saved, but you tapped no Left/Right/Stairs/Arrived buttons, so it has no actions to learn."
    return out


def _count(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def api_save(data: dict = Body(default=None)):
    data = data or {}
    if eng.mode != "labeling":
        return JSONResponse({"error": "No finished recording to save."}, status_code=409)
    info = {k: _count(data.get(k)) for k in ("true_steps", "stairs_down", "stairs_up")}
    if any(v is None for v in info.values()):
        return JSONResponse({"error": "Enter flat steps, stairs down and stairs up (0 if none)."}, status_code=400)
    path = eng.save(info)
    eng.reset("idle")
    return {"saved": path}


def api_discard():
    eng.reset("idle")
    return {"ok": True}


def api_terrain(data: dict = Body(default=None)):
    t = {"flat": 0, "up": 1, "down": 2}.get((data or {}).get("terrain"))
    if t is None or eng.mode != "rec_steps":
        return JSONResponse({"error": "Terrain markers only apply while recording steps."}, status_code=409)
    eng.set_terrain(t)
    return {"ok": True}


def api_mark(data: dict = Body(default=None)):
    action = (data or {}).get("action")
    if eng.mode not in ("rec_demo", "navigate"):
        return JSONResponse({"error": "Start a demo recording or Navigate first."}, status_code=409)
    if action not in CLASSES:
        return JSONResponse({"error": "Unknown action."}, status_code=400)
    eng.mark(action)
    return {"ok": True, "action": action, "steps": eng.steps, "marks": len(eng.marks)}


def api_imu():
    with lock:
        return {"samples": [[round(v, 3) for v in r] for r in eng.live],
                "yaw_deg": round(eng.ahrs.yaw * 57.2958, 1)}


def api_download():
    """All recordings as one zip (data/steps + data/demos) for the laptop."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for sub in ("steps", "demos"):
            d = os.path.join(DATA, sub)
            for name in sorted(os.listdir(d)):
                z.write(os.path.join(d, name), f"data/{sub}/{name}")
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="step-navigator-data.zip"'})


ui.expose_api("GET", "/api/download", api_download)
ui.expose_api("GET", "/api/imu", api_imu)
ui.expose_api("GET", "/api/state", api_state)
ui.expose_api("POST", "/api/start", api_start)
ui.expose_api("POST", "/api/stop", api_stop)
ui.expose_api("POST", "/api/save", api_save)
ui.expose_api("POST", "/api/discard", api_discard)
ui.expose_api("POST", "/api/mark", api_mark)
ui.expose_api("POST", "/api/terrain", api_terrain)



def show_address():
    """Scroll the web UI address across the LED matrix at startup (3 passes)."""
    try:
        time.sleep(5)       # let the sketch finish starting
        url = getattr(ui, "url", None) or f"http://{os.getenv('HOST_IP', '?')}:7000"
        text = url.split("://")[-1].rstrip("/")
        print(f"[matrix] showing {text}")
        matrix_text.scroll(lambda f: Bridge.notify("matrix_frame", f), text, passes=3)
    except Exception as e:                  # never let the display break the app
        print(f"[matrix] could not show address: {e}")


threading.Thread(target=show_address, daemon=True).start()
App.run()
