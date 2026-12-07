"""Behavior-cloning navigation policy: features, turn tracker, numpy MLP."""
import math
import numpy as np

CLASSES = ["straight", "left", "right", "stairs", "arrived"]
LOOKAHEAD = 8        # steps (4 strides): instruction fires up to this many steps before the expert tap
TURN_RAD = 0.7       # ~40 deg of heading change counts as a turn


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


class Tracker:
    """Turns the (steps, yaw) stream into a feature vector. Same code in
    training and on the board, so the two can't drift apart."""
    def __init__(self, dest_idx, n_dest):
        self.dest, self.n_dest = dest_idx, n_dest
        self.yaw0 = None
        self.ref = None
        self.turns = 0
        self.steps_at_turn = 0
        self.hist = []
        self.pending = 0

    def update(self, steps, yaw):
        if self.yaw0 is None:
            self.yaw0 = self.ref = yaw
        self.hist.append(yaw)
        if abs(wrap(yaw - self.ref)) > TURN_RAD:
            self.pending += 1
            if self.pending >= 2:           # stable for 2 strides
                self.turns += 1
                self.steps_at_turn = steps
                self.ref = yaw
                self.pending = 0
        else:
            self.pending = 0
        rel = wrap(yaw - self.yaw0)
        dyaw = wrap(yaw - self.hist[max(0, len(self.hist) - 3)])
        onehot = np.zeros(self.n_dest, dtype=np.float32)
        onehot[self.dest] = 1
        f = [steps / 100, math.sin(rel), math.cos(rel), dyaw / math.pi,
             (steps - self.steps_at_turn) / 50, self.turns / 5,
             wrap(yaw - self.ref) / math.pi]
        return np.concatenate([onehot, np.asarray(f, dtype=np.float32)])


def featurize_demo(demo, dest_idx, n_dest):
    """demo: {'ticks':[{'steps','yaw'}], 'marks':[{'steps','action'}]} -> (X, y)

    Expert demos: marks are the expert's actions; unmarked steps are 'straight'.
    Navigate (DAgger) sessions: ticks carry what the policy showed ('shown'); the
    policy's output counts as approved unless the user corrected it with a mark."""
    tr = Tracker(dest_idx, n_dest)
    ticks = demo["ticks"]
    X = [tr.update(t["steps"], t["yaw"]) for t in ticks]
    marks = sorted(demo["marks"], key=lambda m: m["steps"])
    nav = demo.get("source") == "navigate"
    if nav:     # several taps on the same step: the last one is the user's final answer
        marks = list({m["steps"]: m for m in marks}.values())
    labels = [t.get("shown", "straight") if nav else "straight" for t in ticks]
    if nav:
        # a correction replaces the whole run of the wrong instruction that was on screen
        for m in marks:
            idx = [i for i, t in enumerate(ticks) if t["steps"] <= m["steps"]]
            if not idx or labels[idx[-1]] == m["action"]:
                continue
            lo = hi = idx[-1]
            while lo > 0 and labels[lo - 1] == labels[idx[-1]]:
                lo -= 1
            while hi + 1 < len(ticks) and labels[hi + 1] == labels[idx[-1]]:
                hi += 1
            for i in range(lo, hi + 1):
                labels[i] = m["action"] if 0 <= m["steps"] - ticks[i]["steps"] <= LOOKAHEAD else "straight"
    for i, t in enumerate(ticks):
        for m in marks:
            if 0 <= m["steps"] - t["steps"] <= LOOKAHEAD:
                labels[i] = m["action"]
                break
    return np.asarray(X, dtype=np.float32), np.asarray([CLASSES.index(l) for l in labels])


class Policy:
    def __init__(self, path):
        z = np.load(path)
        self.dests = [str(d) for d in z["dests"]]
        self.layers = [(z[f"w{i}"], z[f"b{i}"]) for i in range(int(z["n_layers"]))]

    def probs(self, x):
        h = x
        for i, (w, b) in enumerate(self.layers):
            h = h @ w + b
            if i < len(self.layers) - 1:
                h = np.maximum(h, 0)
        e = np.exp(h - h.max())
        return e / e.sum()


class Debounce:
    """Instruction only changes after 2 consecutive identical predictions."""
    def __init__(self):
        self.cur, self.cand, self.n = "straight", None, 0

    def update(self, label):
        if label == self.cand:
            self.n += 1
        else:
            self.cand, self.n = label, 1
        if self.n >= 2:
            self.cur = label
        return self.cur
