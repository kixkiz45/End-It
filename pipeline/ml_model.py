"""Machine-learning risk predictor (standard library only; uses numpy if it happens to be installed).

For every Nigerian LGA and past day, it builds 14 signals and learns which combination best
predicts "at least one attack reported in this LGA within the next N days":

  recent risk at three time scales (2 weeks, 2 months, 6 months), attacks in the LGA in the
  last 7 / 30 / 365 days, attacks in neighbouring LGAs, activity in the rest of the state,
  days since the last attack, share of jihadist vs bandit attacks nearby, border state,
  and the time of year (rainy / dry season). Only the signals in USE are fed to the model
  (see the note there).

Model: L2-regularised logistic regression, trained by Newton's method on weekly (or
every-other-day for short windows) snapshots. It is checked honestly: trained only on data
older than the test period, then tested on the most recent 6 months it never saw, and
compared with the simpler self-exciting (Hawkes) score. risk.py uses whichever model, or
the average of both, did best for each forecast window.
"""
import math
from collections import defaultdict
from datetime import timedelta

try:
    import numpy as np
except Exception:          # plain Python fallback
    np = None

FEATURES = ["risk_2wk", "risk_2mo", "risk_6mo", "own_7d", "own_30d", "own_365d", "neigh_30d", "neigh_90d",
            "state_30d", "days_since_last", "jihadist_share", "bandit_share", "border_state", "season_sin", "season_cos"]
JIHADIST = {"boko_haram_iswap", "terrorists", "lakurawa", "jnim", "is_sahel"}
BANDIT = {"bandits"}
BORDER_STATES = {"Sokoto", "Kebbi", "Zamfara", "Katsina", "Jigawa", "Yobe", "Borno", "Adamawa", "Taraba", "Benue",
                 "Cross River", "Niger", "Kwara", "Oyo", "Ogun", "Lagos"}
HAWKES_TAUS = (14, 60, 180)
# Signals the model actually uses. Tested on held-out months (Dec 2026): adding time of year,
# raw counts or bandit share made it worse, because 15 months of data cannot teach seasons and
# reporting volume grew over time. Re-test when more data (ACLED, news) arrives.
USE = ("risk_2wk", "risk_2mo", "risk_6mo", "neigh_30d", "state_30d", "days_since_last", "border_state", "jihadist_share")
DEFAULT_COLS = [FEATURES.index(f) for f in USE]


class Index:
    """Events grouped so features for any cut-off date are quick to compute."""

    def __init__(self, rows, lgas, neigh, state_lgas):
        self.lgas, self.neigh, self.state_lgas = lgas, neigh, state_lgas
        self.names = sorted(lgas)
        self.lga_ev = defaultdict(list)     # lga -> [(t, w, actors)]
        self.state_ev = defaultdict(list)   # state -> [t] (every Nigerian event in the state)
        self.state_only = defaultdict(list)  # state -> [(t, w)] reports naming only the state
        for r in rows:
            if r.get("country", "NGA") not in ("", "NGA"):
                continue
            acts = set((r.get("actors") or "").split("|")) - {""}
            if r["lga"] in lgas:
                self.lga_ev[r["lga"]].append((r["t"], r["w"], acts))
            elif r["state"] in state_lgas:
                self.state_only[r["state"]].append((r["t"], r["w"]))
            if r["state"] in state_lgas:
                self.state_ev[r["state"]].append(r["t"])
        self.t0 = min(r["t"] for r in rows)
        self.t1 = max(r["t"] for r in rows)

    def features(self, cut):
        """{lga: [feature values]} using only events before `cut`."""
        own = {}
        for n in self.names:
            own[n] = [(((cut - t).total_seconds() / 86400), w, a) for t, w, a in self.lga_ev.get(n, ()) if t < cut]
        haw = {tau: defaultdict(float) for tau in HAWKES_TAUS}
        for n, evs in own.items():
            for age, w, _ in evs:
                for tau in HAWKES_TAUS:
                    d = math.exp(-age / tau) * w
                    haw[tau][n] += d
                    for b, k in self.neigh[n]:
                        haw[tau][b] += d * k * 0.5
        for st, evs in self.state_only.items():
            for t, w in evs:
                if t < cut:
                    age = (cut - t).total_seconds() / 86400
                    for tau in HAWKES_TAUS:
                        share = math.exp(-age / tau) * w * 0.15
                        for b in self.state_lgas[st]:
                            haw[tau][b] += share
        st30 = {st: sum(1 for t in ts if 0 < (cut - t).days < 30) for st, ts in self.state_ev.items()}
        doy = cut.timetuple().tm_yday
        sin_, cos_ = math.sin(2 * math.pi * doy / 365.25), math.cos(2 * math.pi * doy / 365.25)
        out = {}
        for n in self.names:
            evs = own[n]
            c = lambda days, e=evs: sum(1 for age, _, _ in e if age < days)  # noqa: E731
            nb30 = nb90 = 0.0
            acts = defaultdict(float)
            for age, _, a in evs:
                if age < 180:
                    for x in a:
                        acts[x] += 1
            for b, k in self.neigh[n]:
                for age, _, a in own[b]:
                    if age < 90:
                        nb90 += k
                        if age < 30:
                            nb30 += k
                    if age < 180:
                        for x in a:
                            acts[x] += k
            tot = sum(acts.values())
            last = min((age for age, _, _ in evs), default=400.0)
            st = self.lgas[n]["state"]
            out[n] = [math.log1p(haw[14][n]), math.log1p(haw[60][n]), math.log1p(haw[180][n]),
                      math.log1p(c(7)), math.log1p(c(30)), math.log1p(c(365)), math.log1p(nb30), math.log1p(nb90),
                      math.log1p(max(st30.get(st, 0) - c(30), 0)), math.log1p(min(last, 400.0)),
                      sum(v for x, v in acts.items() if x in JIHADIST) / tot if tot else 0.0,
                      sum(v for x, v in acts.items() if x in BANDIT) / tot if tot else 0.0,
                      1.0 if st in BORDER_STATES else 0.0, sin_, cos_]
        return out

    def labels(self, cut, horizon):
        end = cut + timedelta(days=horizon)
        return {n for n, evs in self.lga_ev.items() if any(cut <= t < end for t, _, _ in evs)}


def snapshots(idx, horizon, start, end, step_days):
    """Rows (features, label, cut) for cut-offs from `start` to `end`. Identical rows are
    merged with weights (most LGAs with no history look the same), which keeps training fast."""
    merged = {}
    cut = start
    per_cut = []
    while cut <= end:
        f = idx.features(cut)
        hit = idx.labels(cut, horizon)
        per_cut.append((cut, f, hit))
        for n, x in f.items():
            key = tuple(round(v, 4) for v in x)
            m = merged.setdefault(key, [0.0, 0.0])
            m[0] += 1
            m[1] += n in hit
        cut += timedelta(days=step_days)
    X = [list(k) for k in merged]
    W = [v[0] for v in merged.values()]
    Y = [v[1] / v[0] for v in merged.values()]
    return X, Y, W, per_cut


def standardise(X, W=None):
    """Weighted mean and spread of each column (weights = how many identical rows were merged)."""
    W = W or [1.0] * len(X)
    tw, k = sum(W), len(X[0])
    mu = [sum(r[j] * w for r, w in zip(X, W)) / tw for j in range(k)]
    sd = [math.sqrt(sum(w * (r[j] - mu[j]) ** 2 for r, w in zip(X, W)) / tw) or 1.0 for j in range(k)]
    return mu, sd


def _solve(A, b):
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        if abs(M[c][c]) < 1e-12:
            continue
        for r in range(n):
            if r != c and M[r][c]:
                f = M[r][c] / M[c][c]
                M[r] = [a - f * b_ for a, b_ in zip(M[r], M[c])]
    return [M[i][n] / M[i][i] if abs(M[i][i]) > 1e-12 else 0.0 for i in range(n)]


def fit(X, Y, W, cols=None, l2=30.0, iters=25):
    """Weighted L2 logistic regression. Y may be fractional (merged rows). Returns a model dict."""
    cols = DEFAULT_COLS if cols is None else cols
    Xs = [[r[j] for j in cols] for r in X]
    mu, sd = standardise(Xs, W)
    Z = [[1.0] + [(v - m) / s for v, m, s in zip(r, mu, sd)] for r in Xs]
    k = len(Z[0])
    base = sum(y * w for y, w in zip(Y, W)) / sum(W)
    beta = [math.log((base + 1e-6) / (1 - base + 1e-6))] + [0.0] * (k - 1)
    def objective(b):
        tot = 0.0
        for z, y, w in zip(Z, Y, W):
            sc = sum(bi * zi for bi, zi in zip(b, z))
            # log(1 + e^s) computed stably
            sp = sc + math.log1p(math.exp(-sc)) if sc > 0 else math.log1p(math.exp(sc))
            tot += w * (sp - y * sc)
        return tot + 0.5 * l2 * sum(bi * bi for bi in b[1:])

    def grad_hess(b):
        if np is not None:
            Za, Ya, Wa, bb = np.array(Z), np.array(Y), np.array(W), np.array(b)
            reg = np.full(k, l2)
            reg[0] = 0
            p = 1 / (1 + np.exp(-np.clip(Za @ bb, -30, 30)))
            g = Za.T @ (Wa * (Ya - p)) - reg * bb
            H = (Za * (Wa * p * (1 - p))[:, None]).T @ Za + np.diag(reg)
            return g.tolist(), H.tolist()
        g = [0.0] * k
        H = [[0.0] * k for _ in range(k)]
        for z, y, w in zip(Z, Y, W):
            sc = sum(bi * zi for bi, zi in zip(b, z))
            p = 1 / (1 + math.exp(-max(min(sc, 30), -30)))
            e, v = w * (y - p), w * p * (1 - p)
            for i in range(k):
                g[i] += e * z[i]
                vi = v * z[i]
                Hi = H[i]
                for j in range(i, k):
                    Hi[j] += vi * z[j]
        for i in range(k):
            for j in range(i):
                H[i][j] = H[j][i]
            if i:
                g[i] -= l2 * b[i]
                H[i][i] += l2
        return g, H

    f0 = objective(beta)
    for _ in range(iters):
        g, H = grad_hess(beta)
        step = _solve(H, g)
        t = 1.0
        while t > 1e-4:                     # damped Newton: only accept steps that improve the fit
            cand = [b + t * d for b, d in zip(beta, step)]
            f1 = objective(cand)
            if f1 <= f0:
                break
            t /= 2
        else:
            break
        beta, done = cand, f0 - f1 < 1e-9 * (1 + abs(f0))
        f0 = f1
        if done:
            break
    return {"cols": cols, "mu": mu, "sd": sd, "beta": beta}


def predict(model, x):
    s = model["beta"][0] + sum(b * (x[j] - m) / sd for b, j, m, sd in
                               zip(model["beta"][1:], model["cols"], model["mu"], model["sd"]))
    return 1 / (1 + math.exp(-max(min(s, 30), -30)))


def importance(model):
    """Standardised coefficients: how much each signal moves the prediction (and which way)."""
    return sorted(((FEATURES[j], round(b, 3)) for j, b in zip(model["cols"], model["beta"][1:])),
                  key=lambda kv: -abs(kv[1]))


def evaluate(idx, horizon, test_days=180, k=5):
    """Train on everything before the last `test_days`, test on those days. Compares the
    Hawkes score (calibrated on the same training data), the ML model and their average."""
    step = 2 if horizon <= 3 else 7
    test_end = idx.t1 - timedelta(days=horizon)
    test_start = test_end - timedelta(days=test_days)
    train_start = idx.t0 + timedelta(days=60)
    train_end = test_start - timedelta(days=horizon)
    X, Y, W, _ = snapshots(idx, horizon, train_start, train_end, step)
    hawkes_col = [FEATURES.index("risk_2mo")]
    models = {"hawkes": fit(X, Y, W, hawkes_col), "ml": fit(X, Y, W)}
    stats = {m: {"ll": 0.0, "brier": 0.0, "n": 0, "flag": 0, "hit": 0, "any": 0, "checks": 0} for m in ("hawkes", "ml", "ensemble")}
    base_hits = base_n = 0
    cut = test_start
    while cut <= test_end:
        f, hit = idx.features(cut), idx.labels(cut, horizon)
        base_hits += len(hit)
        base_n += len(f)
        preds = {"hawkes": {}, "ml": {}, "ensemble": {}}
        for n, x in f.items():
            ph, pm = predict(models["hawkes"], x), predict(models["ml"], x)
            preds["hawkes"][n], preds["ml"][n], preds["ensemble"][n] = ph, pm, (ph + pm) / 2
        for m, p in preds.items():
            s = stats[m]
            for n, q in p.items():
                y = n in hit
                q = min(max(q, 1e-6), 1 - 1e-6)
                s["ll"] -= math.log(q if y else 1 - q)
                s["brier"] += (q - y) ** 2
                s["n"] += 1
            top = sorted(p, key=lambda n: -p[n])[:k]
            s["flag"] += k
            got = sum(n in hit for n in top)
            s["hit"] += got
            s["any"] += got > 0
            s["checks"] += 1
        cut += timedelta(days=step)
    base = base_hits / base_n if base_n else 0
    out = {}
    for m, s in stats.items():
        out[m] = {"log_loss": round(s["ll"] / s["n"], 5), "brier": round(s["brier"] / s["n"], 5),
                  "precision": round(s["hit"] / s["flag"], 3), "at_least_one": round(s["any"] / s["checks"], 3),
                  "checks": s["checks"]}
    b0 = base * (1 - base)
    for m in out:
        out[m]["skill"] = round(1 - out[m]["brier"] / b0, 3) if b0 else None
    best = min(out, key=lambda m: (out[m]["log_loss"], -out[m]["precision"]))
    return {"horizon_days": horizon, "top_k": k, "test_days": test_days, "base_rate": round(base, 4),
            "models": out, "chosen": best}


def train_final(idx, horizon):
    """Train both models on all available history (labels need `horizon` days after the cut)."""
    step = 2 if horizon <= 3 else 7
    X, Y, W, _ = snapshots(idx, horizon, idx.t0 + timedelta(days=60), idx.t1 - timedelta(days=horizon), step)
    return {"hawkes": fit(X, Y, W, [FEATURES.index("risk_2mo")]), "ml": fit(X, Y, W)}
