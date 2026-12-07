"""Rotate IMU samples so gravity always points to +Z, whatever way up the sensor
is held (one person had it upside down: gravity on -Z). Streaming, so training
and the board do exactly the same thing. Heading about the vertical stays
arbitrary; training handles that with random Z rotations."""
import numpy as np


class GravityAligner:
    def __init__(self, alpha=0.02):          # ~1 s time constant at 50 Hz
        self.alpha, self.g = alpha, None

    def __call__(self, s):
        s = np.asarray(s, np.float64)
        a, w = s[:3], s[3:6]
        self.g = a.copy() if self.g is None else (1 - self.alpha) * self.g + self.alpha * a
        n = np.linalg.norm(self.g)
        if n < 1e-6:
            return s.astype(np.float32)
        gh = self.g / n
        c = gh[2]
        if c < -0.999:
            R = np.diag([1.0, -1.0, -1.0])
        else:
            v = np.cross(gh, [0.0, 0.0, 1.0])
            K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
            R = np.eye(3) + K + K @ K / (1 + c)
        return np.concatenate([R @ a, R @ w]).astype(np.float32)


def align_all(x):
    al = GravityAligner()
    return np.array([al(r) for r in x], np.float32)
