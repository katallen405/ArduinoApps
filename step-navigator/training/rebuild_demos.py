"""Rebuild demo step ticks from the raw IMU saved with each demo, using a step model.

A demo recorded while the on-board step detector missed steps has no ticks. Since
the raw IMU is saved too, run this with a better model and train on the result:

    python rebuild_demos.py ../data/demos --stepnet ../python/models/stepnet.npz --out ../data/demos_rebuilt
    python train_policy.py --demos ../data/demos_rebuilt
"""
import argparse, glob, json, os, sys
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
from ahrs import Mahony
from stepnet import StepNet, StreamCounter


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--stepnet", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    net = StepNet(a.stepnet)
    os.makedirs(a.out, exist_ok=True)
    for jp in sorted(glob.glob(os.path.join(a.folder, "*.json"))):
        d = json.load(open(jp))
        csv = os.path.join(a.folder, d.get("raw_csv", ""))
        if not d.get("raw_csv") or not os.path.exists(csv):
            print(f"{os.path.basename(jp)}: no raw IMU saved, keeping recorded ticks")
            json.dump(d, open(os.path.join(a.out, os.path.basename(jp)), "w"))
            continue
        raw = np.loadtxt(csv, delimiter=",", skiprows=1, ndmin=2)
        c, ah = StreamCounter(net), Mahony()
        yaws, steps_at, ticks, last_t = [], [], [], None
        for r in raw:
            dt = 0.02 if last_t is None else max(0.001, (r[0] - last_t) / 1000)
            last_t = r[0]
            ah.update(r[1:4], r[4:7], dt)
            yaws.append(ah.yaw)
            for idx, _ in c.push(r[1:7]):
                ticks.append({"steps": c.steps, "yaw": yaws[min(idx, len(yaws) - 1)]})
            steps_at.append(c.steps)
        marks = []
        for m in d["marks"]:
            i = min(m.get("sample", len(steps_at)), len(steps_at)) - 1
            marks.append({"steps": steps_at[max(i, 0)], "action": m["action"]})
        out = {"destination": d["destination"], "ticks": ticks, "marks": marks, "rebuilt": True}
        json.dump(out, open(os.path.join(a.out, os.path.basename(jp)), "w"))
        print(f"{os.path.basename(jp)}: {len(ticks)} strides, {len(marks)} marks, {c.steps} steps")


if __name__ == "__main__":
    main()
