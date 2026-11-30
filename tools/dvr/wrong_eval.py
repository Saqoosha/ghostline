"""Wrong-place test, step 3: does any reading separate answers on the course line from answers far off it?
usage: wrong_eval.py <rows.json>    env: RIGHT (2 m), WRONG (8 m)"""
import sys, os, json, numpy as np
R = json.load(open(sys.argv[1])); RIGHT, WRONG = float(os.environ.get("RIGHT", 2)), float(os.environ.get("WRONG", 8))
d = np.array([r["dist"] for r in R]); good, bad = d < RIGHT, d > WRONG
print(f"{len(R)} pairs: {good.sum()} right (< {RIGHT} m off the line), {bad.sum()} wrong (> {WRONG} m)")
def auc(x, hi_is_right=True):                # probability a right answer scores better than a wrong one
    a, b = (x[good], x[bad]) if hi_is_right else (-x[good], -x[bad]); o = np.argsort(np.r_[a, b], kind="stable"); rk = np.empty(len(o)); rk[o] = np.arange(1, len(o) + 1)
    s = np.r_[a, b]                            # average ranks for ties
    for v in np.unique(s):
        k = s == v
        if k.sum() > 1: rk[k] = rk[k].mean()
    return (rk[:len(a)].sum() - len(a) * (len(a) + 1) / 2) / (len(a) * len(b))
feats = [("live inliers (what the tracker saw)", "live_inl", True), ("FlexGlue covisibility", "cov", True), ("FlexGlue matches kept", "keep", True),
         ("FlexGlue mean confidence", "conf_mean", True), ("FlexGlue PnP inliers", "inl", True), ("PnP answer vs rendered pose: position", "dpos", False), ("PnP answer vs rendered pose: rotation", "drot", False)]
print(f"{'reading':42s} {'AUC':>5s} | right p10 / p50 / p90      | wrong p10 / p50 / p90      | wrong rejected when 95% / 99% of right is kept")
for name, k, hi in feats:
    x = np.array([r[k] for r in R], float); g, b = x[good], x[bad]; q = lambda v: " / ".join(f"{t:7.2f}" for t in np.percentile(v, [10, 50, 90]))
    rej = []
    for keepfrac in (95, 99):
        th = np.percentile(g, 100 - keepfrac) if hi else np.percentile(g, keepfrac); rej.append(((b < th) if hi else (b > th)).mean() * 100)
    print(f"{name:42s} {auc(x, hi):5.3f} | {q(g)} | {q(b)} | {rej[0]:5.1f}% / {rej[1]:5.1f}%")
print("\nper cell (right / wrong counts, FlexGlue covisibility p50 for each, live inliers p50 for each):")
for key in sorted({(r["heat"], r["cell"]) for r in R}):
    m = np.array([(r["heat"], r["cell"]) == key for r in R]); cv = np.array([r["cov"] for r in R]); li = np.array([r["live_inl"] for r in R])
    f = lambda a, k: f"{np.median(a[m & k]):6.2f}" if (m & k).any() else "     -"
    print(f"  {key[0]} {key[1]}: {int((m & good).sum()):4d} / {int((m & bad).sum()):4d}   cov {f(cv, good)} / {f(cv, bad)}   live inl {f(li, good)} / {f(li, bad)}")
