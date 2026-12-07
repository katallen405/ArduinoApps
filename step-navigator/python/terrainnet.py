"""Longer-context terrain classifier: flat / stairs up / stairs down.

Looks at ~3 s of IMU ending just after a detected step (the step net only sees
~0.6 s, less than one step, which is too little to tell stairs from flat)."""
import numpy as np

WIN = 150      # samples (3 s)
AHEAD = 8      # samples after the strike included in the window


def window_at(x, idx):
    """(WIN,6) window ending AHEAD samples after idx; zero-padded before the start."""
    end = min(len(x), idx + AHEAD + 1)
    seg = x[max(0, end - WIN):end]
    if len(seg) < WIN:
        seg = np.concatenate([np.zeros((WIN - len(seg), x.shape[1]), np.float32), seg])
    return seg


def conv1d_s(x, w, b, stride=2):
    O, I, K = w.shape
    pad = K // 2
    xp = np.pad(x, ((pad, pad), (0, 0)))
    n = (len(x) + 2 * pad - K) // stride + 1
    out = np.tile(b, (n, 1))
    for k in range(K):
        out += xp[k:k + (n - 1) * stride + 1:stride] @ w[:, :, k].T
    return out


class TerrainNet:
    def __init__(self, path):
        z = np.load(path)
        self.scale = z["scale"]
        self.aligned = bool(z["aligned"]) if "aligned" in z else False
        self.convs = [(z[f"w{i}"], z[f"b{i}"]) for i in range(3)]
        self.fw, self.fb = z["fw"], z["fb"]

    def probs(self, win):
        h = win / self.scale
        for w, b in self.convs:
            h = np.maximum(conv1d_s(h, w, b), 0)
        z = np.concatenate([h.mean(0), h.max(0)]) @ self.fw.T + self.fb
        e = np.exp(z - z.max())
        return e / e.sum()
