# Step Navigator

Foot-mounted MPU-6050 → neural step counter → behavior-cloned walking directions, with a web UI.

```
MPU-6050 (I2C) ─ sketch.ino ─Bridge→ main.py ─┬─ StepNet (1D CNN) → stride events → step count
                                              ├─ Mahony AHRS → heading at each stride
                                              └─ Policy (MLP) ← (dest, steps, heading, turns) → straight/left/right/stairs/arrived
```

## Hardware
- MPU-6050 on the header SDA/SCL pins (`Wire`), Z up. Works **hand-carried** (1 detected event = 1 step) or **foot-mounted** (1 event = 2 steps). Pick one mount and keep it consistent between recording and use; the labeler/trainer record which one.
- Held in the hand, keep the sensor orientation steady. Heading (used for turn detection) will be noisier than from a foot mount.

## Workflow (real data only, no synthetic data anywhere)
1. **Deploy:** `deploy.py step-navigator`, open the web UI (port 7000). With no model yet the app records and shows the live IMU.
2. **Record steps:** UI → *Record steps*, walk a known number of steps (include stopping, turning, stairs), Fill in flat steps, stairs down and stairs up, then Stop & save. Record some flat-only walks and some stair walks. 10+ recordings of 20-60 steps work best.
   Press **Download recordings (zip)** in the UI, then unzip it into this folder so you get `data/steps` and `data/demos`.
3. **Label:** `python3 training/label_steps.py data/steps --mount hand` (or `foot`). It only labels recordings whose detected count matches yours.
4. **Train:** `python3 training/train_steps.py --real data/steps`, copy nothing: it writes `python/models/stepnet.npz`. Redeploy.
5. **Record expert demos:** UI → *Record demo*, type the destination, walk the route, tap Left/Right/Stairs/Arrived as you act. 10+ per destination. `python3 training/train_policy.py --demos data/demos`, redeploy, then *Navigate*.

## Known limitations
- No models ship with the repo. Accuracy is whatever your recordings give you.
- Yaw comes from gyro integration with no magnetometer; it drifts, so only start-relative heading over short routes is used.
- Pure behavior cloning compounds errors when the user deviates from demos. Collect demos with natural variation (or add DAgger-style corrections later).
- `Bridge.notify` per sample at 50 Hz and the `WebUI.expose_api` handler signatures follow App Lab conventions but haven't been run on the board.
