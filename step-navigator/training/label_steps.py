"""Weakly label recorded walks with a classical detector (real recordings only).

For each data/steps/*.csv it finds heel strikes of the instrumented foot:
swing = peak in gyro magnitude, strike = largest accel-magnitude jolt just after.
It writes "strikes" into the matching .json and compares 2*strikes with the
step count you entered. Recordings that disagree by more than --tol are NOT
written: fix or re-record those.

    python label_steps.py data/steps --mount hand
"""
import argparse, glob, json, os
import numpy as np

FS = 50


def detect(x, gyro_thr=120.0):
    g = np.linalg.norm(x[:, 3:6], axis=1)
    g = np.convolve(g, np.ones(5) / 5, "same")
    a = np.abs(np.linalg.norm(x[:, :3], axis=1) - 1.0)
    peaks = [i for i in range(2, len(g) - 2) if g[i] > gyro_thr and g[i] >= g[i - 1] and g[i] > g[i + 1]]
    keep = []
    for i in sorted(peaks, key=lambda i: -g[i]):
        if all(abs(i - j) >= int(0.6 * FS) for j in keep):
            keep.append(i)
    strikes = []
    for i in sorted(keep):
        w = a[i:i + int(0.4 * FS)]
        if len(w):
            strikes.append(i + int(w.argmax()))
    return strikes


def vertical_bounce(x):
    """Hand-carried: one vertical bounce per step. Vertical = along smoothed gravity."""
    grav = np.stack([np.convolve(x[:, k], np.ones(FS) / FS, "same") for k in range(3)], 1)
    grav /= np.linalg.norm(grav, axis=1, keepdims=True) + 1e-9
    v = (x[:, :3] * grav).sum(1)
    return np.convolve(v, np.ones(3) / 3, "same") - np.convolve(v, np.ones(25) / 25, "same")


def detect_with_counts(x, quotas, terrain=None):
    """Keep exactly the N strongest bounces you counted (per terrain if markers exist).

    quotas: {terrain_id: n} (use {0: n_total} without markers). Returns (strikes, problem|None).
    Refuses physically implausible requests (more than 3.5 steps/s on average)."""
    n_total = sum(quotas.values())
    if n_total / (len(x) / FS) > 3.5:
        return [], f"{n_total} steps in {len(x)/FS:.0f} s is too fast to be right"
    v = vertical_bounce(x)
    cand = [i for i in range(2, len(v) - 2) if v[i] > 0.02 and v[i] >= v[i - 1] and v[i] > v[i + 1]]
    left, keep = dict(quotas), []
    for i in sorted(cand, key=lambda i: -v[i]):
        t = int(terrain[i]) if terrain is not None else 0
        if left.get(t, 0) > 0 and all(abs(i - j) >= int(0.3 * FS) for j in keep):
            keep.append(i)
            left[t] -= 1
    short = {t: n for t, n in left.items() if n > 0}
    if short:
        return sorted(keep), f"could not find enough bounces for {short}"
    return sorted(keep), None


def detect_hand(x):
    v = vertical_bounce(x)
    thr = max(0.04, 0.8 * v.std())
    peaks = [i for i in range(2, len(v) - 2) if v[i] > thr and v[i] >= v[i - 1] and v[i] > v[i + 1]]
    keep = []
    for i in sorted(peaks, key=lambda i: -v[i]):
        if all(abs(i - j) >= int(0.3 * FS) for j in keep):
            keep.append(i)
    return sorted(keep)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--mount", choices=["foot", "hand"], required=True,
                    help="foot: 1 event = 2 steps. hand (carried): 1 event = 1 step")
    ap.add_argument("--use-counts", action="store_true",
                    help="for recordings the threshold labeler gets wrong, keep exactly the number of strongest "
                         "bounces you counted (per terrain when markers exist)")
    ap.add_argument("--tol", type=float, default=0.05, help="allowed relative step-count mismatch")
    a = ap.parse_args()
    for f in sorted(glob.glob(os.path.join(a.folder, "*.csv"))):
        raw = np.loadtxt(f, delimiter=",", skiprows=1, ndmin=2)
        x = raw[:, 1:7]
        meta_p = f[:-4] + ".json"
        meta = json.load(open(meta_p)) if os.path.exists(meta_p) else {}
        if meta.get("exclude"):
            print(f"{os.path.basename(f)}: excluded (exclude flag), skipped")
            continue
        spe = 2 if a.mount == "foot" else 1
        st = detect(x) if a.mount == "foot" else detect_hand(x)
        flat = meta.get("true_steps")
        # every stair is a footfall too, so it counts toward the expected total
        k = meta.get("footfalls_per_stair", 1)      # e.g. 2 if both feet go on every stair
        true = None if flat is None else flat + k * (meta.get("stairs_down", 0) + meta.get("stairs_up", 0))
        ok = true is not None and abs(spe * len(st) - true) <= max(2, a.tol * true)
        if not ok and a.use_counts and true is not None and a.mount == "hand":
            terrain = raw[:, 7].astype(int) if raw.shape[1] >= 8 else None
            if terrain is not None:
                quotas = {0: flat, 1: k * meta.get("stairs_up", 0), 2: k * meta.get("stairs_down", 0)}
                quotas = {t: n for t, n in quotas.items() if n}
            else:
                quotas = {0: true}
            st2, problem = detect_with_counts(x, quotas, terrain)
            if problem:
                print(f"    count-constrained: SKIPPED ({problem})")
            else:
                gaps = np.diff(st2) / FS
                print(f"    count-constrained: kept {len(st2)} bounces matching your counts "
                      f"(median gap {np.median(gaps):.2f}s, max {gaps.max():.1f}s)")
                st, ok = st2, True
        print(f"{os.path.basename(f)}: {len(st)} events = {spe*len(st)} steps, you counted {true} -> {'OK, labelled' if ok else 'MISMATCH, skipped'}")
        if raw.shape[1] >= 8 and st:
            terr = raw[np.clip(st, 0, len(raw) - 1), 7].astype(int)
            print(f"    terrain markers: flat {int((terr == 0).sum())}, up {int((terr == 1).sum())} "
                  f"(you said {meta.get('stairs_up', 0)}), down {int((terr == 2).sum())} (you said {meta.get('stairs_down', 0)})")
        if ok:
            meta["steps_per_event"] = spe
            meta["strikes"] = [int(i) for i in st]
            json.dump(meta, open(meta_p, "w"))


if __name__ == "__main__":
    main()
