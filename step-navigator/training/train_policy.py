"""Behavior cloning of the navigation policy.
python train_policy.py [--demos data/demos]   (omit to use synthetic demos)"""
import argparse, glob, json, os, sys
import numpy as np, torch, torch.nn as nn

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "python"))
from policy import CLASSES, featurize_demo, Tracker, Policy, Debounce, LOOKAHEAD


def load(folder):
    return [json.load(open(f)) for f in sorted(glob.glob(os.path.join(folder, "*.json")))]


def fit(X, y, epochs=300, seed=0):
    torch.manual_seed(seed)
    net = nn.Sequential(nn.Linear(X.shape[1], 64), nn.ReLU(), nn.Linear(64, 64), nn.ReLU(),
                        nn.Linear(64, len(CLASSES)))
    cnt = np.bincount(y, minlength=len(CLASSES)).clip(1)
    w = torch.tensor((len(y) / (len(CLASSES) * cnt)) ** 0.5, dtype=torch.float32)
    opt = torch.optim.Adam(net.parameters(), 3e-3, weight_decay=1e-4)
    Xt, yt = torch.tensor(X), torch.tensor(y)
    for _ in range(epochs):
        loss = nn.functional.cross_entropy(net(Xt), yt, weight=w)
        opt.zero_grad(); loss.backward(); opt.step()
    return net


def export(net, dests, path):
    d = {"dests": np.array(dests), "n_layers": 3}
    lin = [m for m in net if isinstance(m, nn.Linear)]
    for i, m in enumerate(lin):
        d[f"w{i}"] = m.weight.detach().numpy().T
        d[f"b{i}"] = m.bias.detach().numpy()
    np.savez(path, **d)


def rollout(pol, demo, di):
    """Replay a demo's observation stream through the policy; return fired instructions."""
    tr, db, fired, last = Tracker(di, len(pol.dests)), Debounce(), [], "straight"
    for t in demo["ticks"]:
        p = pol.probs(tr.update(t["steps"], t["yaw"]))
        cur = db.update(CLASSES[int(p.argmax())])
        if cur != "straight" and cur != last:
            fired.append((t["steps"], cur))
        last = cur
    return fired


def event_metrics(pol, demos, dests):
    hit = miss = false_alarm = 0
    for d in demos:
        fired = rollout(pol, d, dests.index(d["destination"]))
        used = set()
        for m in d["marks"]:
            ok = [k for k, (s, a) in enumerate(fired) if k not in used and a == m["action"]
                  and -LOOKAHEAD - 2 <= m["steps"] - s <= LOOKAHEAD + 2]
            if ok:
                used.add(ok[0]); hit += 1
            else:
                miss += 1
        false_alarm += len(fired) - len(used)
    return hit, miss, false_alarm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demos", required=True, help="folder of demo .json files, e.g. data/demos")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "python", "models", "policy.npz"))
    ap.add_argument("--min-demos", type=int, default=8)
    a = ap.parse_args()
    demos = load(a.demos)
    if len(demos) < a.min_demos:
        sys.exit(f"Need more demos in {a.demos} (found {len(demos)}); record several per destination.")
    dests = sorted({d["destination"] for d in demos})
    print(f"{len(demos)} demos, destinations: {dests}")

    def feats(ds):
        parts = [featurize_demo(d, dests.index(d["destination"]), len(dests)) for d in ds]
        return np.concatenate([p[0] for p in parts]), np.concatenate([p[1] for p in parts])

    # leave-one-demo-out style check: hold out every 4th demo
    expert = [d for d in demos if d.get("source") != "navigate"]
    nav = [d for d in demos if d.get("source") == "navigate"]
    print(f"{len(expert)} expert demos + {len(nav)} navigate (DAgger) sessions")
    test = expert[3::4]; train = [d for d in demos if d not in test]
    if len(expert) >= 8:
        net = fit(*feats(train))
        export(net, dests, a.out)
        pol = Policy(a.out)
        Xte, yte = feats(test)
        acc = np.mean([CLASSES[int(pol.probs(x).argmax())] == CLASSES[c] for x, c in zip(Xte, yte)])
        h, m, f = event_metrics(pol, test, dests)
        print(f"held-out per-step acc {acc:.3f} | instruction events: {h} hit, {m} missed, {f} false alarms")
    else:
        print("fewer than 8 demos: no held-out check; the policy will mostly replay what it saw")
    # final model on everything
    net = fit(*feats(demos)); export(net, dests, a.out)
    pol = Policy(a.out)
    h, m, f = event_metrics(pol, expert, dests)
    print(f"on the training expert demos: {h} hit, {m} missed, {f} false alarms")
    print("saved", os.path.normpath(a.out))


if __name__ == "__main__":
    main()
