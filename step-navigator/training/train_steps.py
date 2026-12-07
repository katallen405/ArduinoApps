"""Train the step-detection CNN (+ per-step terrain: flat / stairs up / stairs down).

    python train_steps.py --real ../data/steps

Real recordings only. Terrain labels come from the recorder's Flat/Up/Down
markers (csv column 8). Recordings without markers train terrain as all-flat if
their stair counts are 0, and are excluded from the terrain loss otherwise."""
import argparse, glob, json, os, sys
import numpy as np, torch, torch.nn as nn

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "python"))
from stepnet import StepNet, StreamCounter, DILATIONS
from gravity import align_all

SCALE = np.array([2, 2, 2, 400, 400, 400], np.float32)
TERR = ["flat", "up", "down"]
SPE = set()


def rotate_z(x, ang):
    """Rotate accel+gyro about the vertical (Z) axis: X-toward-toes is only approximately true."""
    c, sn = np.cos(ang), np.sin(ang)
    R = np.array([[c, -sn, 0], [sn, c, 0], [0, 0, 1]], np.float32)
    return np.concatenate([x[:, :3] @ R.T, x[:, 3:] @ R.T], 1)


def targets(T, strikes, sigma=2.0):
    t = np.arange(T)[:, None]
    return np.exp(-((t - np.asarray(strikes)[None]) ** 2) / (2 * sigma ** 2)).max(1).astype(np.float32)


def load_real(folder, assume_stairs=False):
    """-> list of (name, x (T,6), strike indices, terrain (T,) int [-1 = unknown], your total step count)"""
    out = []
    for f in sorted(glob.glob(os.path.join(folder, "*.csv"))):
        meta_p = f[:-4] + ".json"
        if not os.path.exists(meta_p):
            continue
        m = json.load(open(meta_p))
        if "strikes" not in m or m.get("exclude"):
            continue
        raw = np.loadtxt(f, delimiter=",", skiprows=1, ndmin=2)
        strikes = np.asarray(m["strikes"])
        up, down = m.get("stairs_up") or 0, m.get("stairs_down") or 0
        flat = m.get("true_steps") or 0
        total = flat + m.get("footfalls_per_stair", 1) * (up + down)
        if raw.shape[1] >= 8:
            terr = raw[:, 7].astype(np.int64)
        elif up + down == 0:
            terr = np.zeros(len(raw), np.int64)              # flat-only walk
        elif assume_stairs and total and (up + down) / total >= 0.8:
            # (nearly) all stairs, no markers: call the whole walking span that terrain
            terr = np.full(len(raw), -1, np.int64)
            terr[max(0, strikes.min() - 10):strikes.max() + 11] = 1 if up > down else 2
        else:
            terr = np.full(len(raw), -1, np.int64)           # mixed, no markers: unknown
        out.append((os.path.basename(f), align_all(raw[:, 1:7]), strikes, terr, total or None))
        SPE.add(int(m.get("steps_per_event", 1)))
    return out


class Net(nn.Module):
    """Outputs per timestep: [step logit, flat, up, down logits]."""
    def __init__(self):
        super().__init__()
        ch = [6, 16, 32, 32, 4]
        ks = [5, 5, 5, 1]
        self.convs = nn.ModuleList(
            nn.Conv1d(ch[i], ch[i + 1], ks[i], dilation=d, padding=d * (ks[i] // 2))
            for i, d in enumerate(DILATIONS))

    def forward(self, x):  # (B,T,6) -> (B,T,4)
        h = x.transpose(1, 2)
        for i, c in enumerate(self.convs):
            h = c(h)
            if i < len(self.convs) - 1:
                h = torch.relu(h)
        return h.transpose(1, 2)


def export(net, path, spe, step_only=False):
    d = {"scale": SCALE, "steps_per_event": np.int32(spe), "aligned": np.int32(1)}
    for i, c in enumerate(net.convs):
        w, b = c.weight.detach().numpy(), c.bias.detach().numpy()
        if step_only and i == len(net.convs) - 1:
            w, b = w[:1], b[:1]          # keep only the step output
        d[f"w{i}"], d[f"b{i}"] = w, b
    np.savez(path, **d)


def fit(data, epochs, rng, terrain_w=0.5):
    net = Net()
    opt = torch.optim.Adam(net.parameters(), 3e-3)
    tw = torch.tensor([1.0, 2.0, 2.0])
    L = 200
    for ep in range(epochs):
        xs, ys, ts = [], [], []
        for _ in range(64 * 8):
            _, x, st, t, _ = data[rng.integers(len(data))]
            i = rng.integers(0, len(x) - L)
            xs.append(rotate_z(x[i:i + L], rng.uniform(-0.5, 0.5)) / SCALE)
            ys.append(targets(len(x), st)[i:i + L])
            ts.append(t[i:i + L])
        X, Y, Tt = torch.tensor(np.array(xs)), torch.tensor(np.array(ys)), torch.tensor(np.array(ts))
        M = (Tt >= 0).float()
        Tt = Tt.clamp(min=0)
        for b in range(0, len(X), 64):
            out = net(X[b:b + 64])
            l_step = nn.functional.binary_cross_entropy_with_logits(out[..., 0], Y[b:b + 64], pos_weight=torch.tensor(8.0))
            ce = nn.functional.cross_entropy(out[..., 1:].reshape(-1, 3), Tt[b:b + 64].reshape(-1), weight=tw, reduction="none")
            m = M[b:b + 64].reshape(-1)
            loss = l_step + terrain_w * (ce * m).sum() / m.sum().clamp(min=1)
            opt.zero_grad(); loss.backward(); opt.step()
    return net


def evaluate(path, test, spe, rows, conf):
    """Run the exact streaming numpy path used on the board over held-out recordings."""
    sn = StepNet(path)
    for name, x, st, t, total in test:
        c = StreamCounter(sn, align=False)      # x is already gravity-aligned
        ev = []
        for row in x:
            ev += c.push(row)
        tc = [n * spe for n in c.terrain_counts]
        rows.append((name, c.steps, total, tc))
        for k in st:
            near = [te for (idx, te) in ev if abs(idx - k) <= 6]
            if near and k < len(t) and t[k] >= 0:
                conf[t[k], near[0]] += 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", required=True, help="folder of labelled recordings, e.g. ../data/steps")
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--folds", type=int, default=3, help="cross-validation folds (0 = skip)")
    ap.add_argument("--step-only", action="store_true",
                    help="train/export only the step output (terrain comes from train_terrain.py)")
    ap.add_argument("--assume-stairs", action="store_true",
                    help="unmarked recordings that are >=80%% stairs count as all-up or all-down")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "python", "models", "stepnet.npz"))
    a = ap.parse_args()
    rng = np.random.default_rng(0)
    torch.manual_seed(0)
    sessions = load_real(a.real, a.assume_stairs)
    if len(sessions) < 3:
        sys.exit(f"Need >=3 labelled recordings in {a.real} (found {len(sessions)}). "
                 "Record with the app, then run label_steps.py.")
    if len(SPE) != 1:
        sys.exit(f"Recordings mix mounts (steps_per_event {sorted(SPE)}); train one mount at a time.")
    spe = SPE.pop()

    tcount = np.zeros(3, int)
    for _, x, st, t, _ in sessions:
        ks = st[st < len(t)]
        tcount += np.bincount(t[ks][t[ks] >= 0], minlength=3)
    print(f"{len(sessions)} recordings; terrain-labelled events (flat/up/down): {tcount.tolist()}")
    if tcount[1] < 30 or tcount[2] < 30:
        print("WARNING: few stairs-up/down events with terrain labels; the terrain output will be weak.")

    if a.folds:
        order = rng.permutation(len(sessions))
        rows, conf = [], np.zeros((3, 3), int)
        tmp = a.out + ".cv.npz"
        for k in range(a.folds):
            te = [sessions[i] for i in order[k::a.folds]]
            tr = [sessions[i] for i in order if i not in set(order[k::a.folds])]
            export(fit(tr, a.epochs, rng, 0.0 if a.step_only else 0.5), tmp, spe, a.step_only)
            evaluate(tmp, te, spe, rows, conf)
            print(f"  fold {k+1}/{a.folds} done")
        os.remove(tmp)
        print("\ncross-validated (never trained on the recording it is tested on):")
        err = []
        for name, pred, total, tc in sorted(rows):
            if total:
                err.append(abs(pred - total))
            print(f"  {name}: predicted {pred} steps (flat {tc[0]}, up {tc[1]}, down {tc[2]}), you counted {total}")
        print(f"  mean abs step-count error {np.mean(err):.2f}")
        if conf.sum():
            print("  terrain at true steps (rows true flat/up/down, cols predicted):")
            print("  " + str(conf).replace("\n", "\n  "))
            for i, nme in enumerate(TERR):
                if conf[i].sum():
                    print(f"    {nme}: {conf[i, i]}/{conf[i].sum()} correct")

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    export(fit(sessions, a.epochs, rng, 0.0 if a.step_only else 0.5), a.out, spe, a.step_only)
    print("\nfinal model (trained on all recordings) saved to", os.path.normpath(a.out))


if __name__ == "__main__":
    main()
