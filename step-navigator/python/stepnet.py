"""Numpy inference for the step-detection CNN + streaming stride counter.

The net is fully convolutional: (T,6) IMU -> (T,) probability that a heel
strike of the instrumented foot happens at that sample. One foot only sees
its own strides, so a foot mount needs steps_per_event = 2; a hand-carried sensor sees every step (1). The value is stored in the model file."""
import numpy as np

FS = 50
DILATIONS = (1, 2, 4, 1)
MIN_DIST = 12   # samples (0.24 s) between strikes
THRESH = 0.5


def conv1d(x, w, b, d):
    O, I, K = w.shape
    pad = d * (K // 2)
    xp = np.pad(x, ((pad, pad), (0, 0)))
    T = x.shape[0]
    out = np.tile(b, (T, 1))
    for k in range(K):
        out += xp[k * d:k * d + T] @ w[:, :, k].T
    return out


class StepNet:
    def __init__(self, path):
        z = np.load(path)
        self.scale = z["scale"]
        self.aligned = bool(z["aligned"]) if "aligned" in z else False   # trained on gravity-aligned data
        self.steps_per_event = int(z["steps_per_event"]) if "steps_per_event" in z else 1
        self.layers = [(z[f"w{i}"], z[f"b{i}"], d) for i, d in enumerate(DILATIONS)]

    @property
    def has_terrain(self):
        return self.layers[-1][0].shape[0] >= 4

    def forward_all(self, x):
        """-> (step probability (T,), terrain probs (T,3) [flat, up, down] or None for old models)"""
        h = x / self.scale
        for i, (w, b, d) in enumerate(self.layers):
            h = conv1d(h, w, b, d)
            if i < len(self.layers) - 1:
                h = np.maximum(h, 0)
        p = 1 / (1 + np.exp(-h[:, 0]))
        tp = None
        if h.shape[1] >= 4:
            z = h[:, 1:4] - h[:, 1:4].max(1, keepdims=True)
            e = np.exp(z)
            tp = e / e.sum(1, keepdims=True)
        return p, tp

    def forward(self, x):
        return self.forward_all(x)[0]


def find_peaks(p, thr=THRESH, min_dist=MIN_DIST):
    idx = [i for i in range(1, len(p) - 1) if p[i] >= thr and p[i] >= p[i - 1] and p[i] > p[i + 1]]
    idx.sort(key=lambda i: -p[i])
    keep = []
    for i in idx:
        if all(abs(i - j) >= min_dist for j in keep):
            keep.append(i)
    return sorted(keep)


class StreamCounter:
    """Feed samples one at a time; push() returns [(absolute strike index, terrain 0/1/2)]."""
    def __init__(self, net, terrain=None, win=None, hop=10, margin=8, align=True):
        self.net, self.terrain = net, terrain
        self.win, self.hop, self.margin = win or (200 if terrain else 150), hop, margin
        self.recent = []            # last few terrain probability vectors (smoothing)
        if terrain is not None and getattr(terrain, "aligned", False) != net.aligned:
            raise ValueError("step model and terrain model disagree about gravity alignment: retrain them together")
        self.aligner = None
        if net.aligned and align:
            from gravity import GravityAligner
            self.aligner = GravityAligner()
        self.buf = []
        self.n = 0          # absolute index of next sample
        self.last = -10**9
        self.events = 0
        self.terrain_counts = [0, 0, 0]   # events: flat, up, down
        self.pmax = 0.0     # recent peak probability (for the UI)

    def push(self, sample):
        if self.aligner is not None:
            sample = self.aligner(sample)
        self.buf.append(sample)
        self.n += 1
        if len(self.buf) > self.win:
            self.buf.pop(0)
        if self.n % self.hop or len(self.buf) < 40:
            return []
        p, tp = self.net.forward_all(np.asarray(self.buf, dtype=np.float32))
        base = self.n - len(self.buf)
        self.pmax = float(p.max())
        new = []
        for i in find_peaks(p):
            if i > len(p) - self.margin:
                continue            # not settled yet
            a = base + i
            if a - self.last >= MIN_DIST:
                self.last = a
                terr = 0
                if self.terrain is not None:   # long-context classifier, smoothed over last 3 steps
                    from terrainnet import window_at
                    self.recent = (self.recent + [self.terrain.probs(window_at(np.asarray(self.buf, np.float32), i))])[-3:]
                    terr = int(np.mean(self.recent, 0).argmax())
                elif tp is not None:    # step net's own terrain head (short context)
                    terr = int(tp[max(0, i - 8):i + 9].mean(0).argmax())
                self.terrain_counts[terr] += 1
                new.append((a, terr))
        self.events += len(new)
        return new

    @property
    def steps(self):
        return self.events * self.net.steps_per_event
