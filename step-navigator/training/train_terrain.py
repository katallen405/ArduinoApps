"""Train the long-context terrain classifier (flat / stairs up / stairs down).

    python train_terrain.py --real ../data/steps --assume-stairs

Uses the strike labels from label_steps.py and the terrain markers (or the
all-stairs assumption). Cross-validates BY RECORDING before the final fit."""
import argparse, os, sys
import numpy as np, torch, torch.nn as nn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "python"))
from terrainnet import TerrainNet, WIN, window_at
from stepnet import StepNet, StreamCounter
import train_steps as TS
from train_steps import load_real, rotate_z, SCALE

TERR = ["flat", "up", "down"]


class TNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.convs = nn.ModuleList([nn.Conv1d(6, 16, 5, 2, 2), nn.Conv1d(16, 32, 5, 2, 2), nn.Conv1d(32, 32, 5, 2, 2)])
        self.drop = nn.Dropout(0.3)
        self.fc = nn.Linear(64, 3)

    def forward(self, x):  # (B,WIN,6)
        h = x.transpose(1, 2)
        for c in self.convs:
            h = torch.relu(c(h))
        return self.fc(self.drop(torch.cat([h.mean(2), h.amax(2)], 1)))


def export(net, path):
    d = {"scale": SCALE, "aligned": np.int32(1)}
    for i, c in enumerate(net.convs):
        d[f"w{i}"] = c.weight.detach().numpy(); d[f"b{i}"] = c.bias.detach().numpy()
    d["fw"] = net.fc.weight.detach().numpy(); d["fb"] = net.fc.bias.detach().numpy()
    np.savez(path, **d)


def samples(sessions):
    """(recording idx, strike) pairs that have a terrain label, grouped by class."""
    by = [[], [], []]
    for si, (_, x, st, t, _) in enumerate(sessions):
        for k in st:
            if k < len(t) and t[k] >= 0:
                by[t[k]].append((si, int(k)))
    return by


def fit(sessions, rng, iters=500):
    by = samples(sessions)
    net = TNet()
    opt = torch.optim.Adam(net.parameters(), 2e-3, weight_decay=1e-3)
    for it in range(iters):
        xs, ys = [], []
        for _ in range(64):
            c = int(rng.integers(3))           # class-balanced sampling
            if not by[c]:
                continue
            si, k = by[c][rng.integers(len(by[c]))]
            x = sessions[si][1]
            w = window_at(x, int(np.clip(k + rng.integers(-3, 4), 0, len(x) - 1)))
            w = rotate_z(w, rng.uniform(-0.5, 0.5)) * rng.uniform(0.9, 1.1)
            xs.append(w / SCALE); ys.append(c)
        net.train()
        loss = nn.functional.cross_entropy(net(torch.tensor(np.array(xs, np.float32))), torch.tensor(ys))
        opt.zero_grad(); loss.backward(); opt.step()
    net.eval()
    return net


def evaluate(path, test, step_model, rows, conf_raw, conf_smooth, e2e):
    tn = TerrainNet(path)
    for name, x, st, t, total in test:
        raw, smooth, recent = [], [], []
        for k in st:
            pv = tn.probs(window_at(x, int(k)))
            recent = (recent + [pv])[-3:]
            if k < len(t) and t[k] >= 0:
                conf_raw[t[k], int(pv.argmax())] += 1
                conf_smooth[t[k], int(np.mean(recent, 0).argmax())] += 1
            smooth.append(int(np.mean(recent, 0).argmax()))
        spe = int(step_model.steps_per_event)
        rows.append((name, [smooth.count(i) * spe for i in range(3)]))
        # end to end: detected steps + this terrain model, as on the board
        c = StreamCounter(step_model, tn, align=False)
        for row in x:
            c.push(row)
        e2e.append((name, c.steps, total, [n * spe for n in c.terrain_counts]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", required=True)
    ap.add_argument("--assume-stairs", action="store_true")
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--stepnet", default=os.path.join(HERE, "..", "python", "models", "stepnet.npz"))
    ap.add_argument("--out", default=os.path.join(HERE, "..", "python", "models", "terrainnet.npz"))
    a = ap.parse_args()
    rng = np.random.default_rng(0); torch.manual_seed(0)
    sessions = load_real(a.real, a.assume_stairs)
    by = samples(sessions)
    print(f"{len(sessions)} recordings; labelled step events flat/up/down: {[len(b) for b in by]}")
    step_model = StepNet(a.stepnet)

    order = rng.permutation(len(sessions))
    rows, e2e = [], []
    conf_raw, conf_smooth = np.zeros((3, 3), int), np.zeros((3, 3), int)
    tmp = a.out + ".cv.npz"
    for k in range(a.folds):
        te_idx = set(order[k::a.folds])
        te = [sessions[i] for i in order if i in te_idx]
        tr = [sessions[i] for i in order if i not in te_idx]
        export(fit(tr, rng), tmp)
        evaluate(tmp, te, step_model, rows, conf_raw, conf_smooth, e2e)
        print(f"  fold {k+1}/{a.folds} done")
    if os.path.exists(tmp):
        os.remove(tmp)

    for title, conf in (("per step, raw", conf_raw), ("per step, smoothed over last 3 steps (as on the board)", conf_smooth)):
        print(f"\nterrain, held-out recordings, {title} (rows true flat/up/down, cols predicted):")
        print(conf)
        print("  " + "  ".join(f"{TERR[i]} {conf[i, i]}/{conf[i].sum()}" for i in range(3)))
    print("\nend to end (detected steps + terrain, held-out terrain model; step model saw these recordings so"
          " its detection is optimistic):")
    for name, pred, total, tc in sorted(e2e):
        print(f"  {name}: {pred} steps vs {total} counted -> flat {tc[0]} up {tc[1]} down {tc[2]}")

    export(fit(sessions, rng), a.out)
    print("\nfinal terrain model (trained on all recordings) saved to", os.path.normpath(a.out))


if __name__ == "__main__":
    main()
