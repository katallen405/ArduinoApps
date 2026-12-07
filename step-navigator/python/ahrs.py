"""Tiny Mahony filter (no magnetometer). Yaw drifts slowly; we only use
heading *relative to the start*, sampled once per step."""
import math


class Mahony:
    def __init__(self, kp=2.0):
        self.q = [1.0, 0.0, 0.0, 0.0]
        self.kp = kp

    def update(self, acc, gyr_dps, dt):
        qw, qx, qy, qz = self.q
        gx, gy, gz = (math.radians(g) for g in gyr_dps)
        ax, ay, az = acc
        n = math.sqrt(ax * ax + ay * ay + az * az)
        # Only trust gravity when roughly static (|a| ~ 1 g), i.e. during stance
        if 0.85 < n < 1.15:
            ax, ay, az = ax / n, ay / n, az / n
            vx = 2 * (qx * qz - qw * qy)
            vy = 2 * (qw * qx + qy * qz)
            vz = qw * qw - qx * qx - qy * qy + qz * qz
            ex, ey, ez = ay * vz - az * vy, az * vx - ax * vz, ax * vy - ay * vx
            gx += self.kp * ex
            gy += self.kp * ey
            gz += self.kp * ez
        h = 0.5 * dt
        dw = -qx * gx - qy * gy - qz * gz
        dx = qw * gx + qy * gz - qz * gy
        dy = qw * gy - qx * gz + qz * gx
        dz = qw * gz + qx * gy - qy * gx
        qw, qx, qy, qz = qw + dw * h, qx + dx * h, qy + dy * h, qz + dz * h
        m = math.sqrt(qw * qw + qx * qx + qy * qy + qz * qz)
        self.q = [qw / m, qx / m, qy / m, qz / m]

    @property
    def yaw(self):
        """Heading (rad) of the sensor X axis (mount X toward the toes)."""
        qw, qx, qy, qz = self.q
        return math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
