"""Matcher comparison on hard frames, step 3: who returns the position?
Each frame was rendered at its pose and PROBE m to the side. A matcher that measures the position gives the same answer
from both renders (k near 0); one that echoes the render viewpoint gives answers PROBE apart (k near 1).
usage: probe_eval.py <cam json> <poses.json> <pairs dir> name=<dir> ...   (name "mast3r" reads a/b from the pairs)
env: PROBE (2.0), MIN_INL (100), KMAX (0.5), RANGES (e.g. 355-399,1352-1364)"""
import sys, os, glob, json, numpy as np, cv2
from scipy.spatial.transform import Rotation as Rot
camj, posej, pairs = sys.argv[1:4]; runs = dict(a.split("=", 1) for a in sys.argv[4:])
PROBE, MIN_INL, KMAX = float(os.environ.get("PROBE", 2.0)), int(os.environ.get("MIN_INL", 100)), float(os.environ.get("KMAX", 0.5))
cam = json.load(open(camj)); W, H = cam["width"], cam["height"]; RW = 512; s = RW / W; RH = int(round(H * s))
Kfull = np.array([[cam["fx"], 0, cam["cx"]], [0, cam["fy"], cam["cy"]], [0, 0, 1]]); Kr = Kfull * [[s], [s], [1]]
fk = cam["source_fisheye"]; Kf = np.array([[fk["fx"], 0, fk["cx"]], [0, fk["fy"], fk["cy"]], [0, 0, 1]])
m1, m2 = cv2.fisheye.initUndistortRectifyMap(Kf, np.array(fk["k"]), np.eye(3), Kfull, (W, H), cv2.CV_16SC2)
osd = np.full((H, W), 255, np.uint8); osd[:82] = 0; osd[632:] = 0
qvalid = cv2.resize((cv2.erode(cv2.remap(osd, m1, m2, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0), np.ones((9, 9), np.uint8)) > 0).astype(np.uint8), (RW, RH), interpolation=cv2.INTER_NEAREST) > 0
P = json.load(open(posej))["poses"]
files = sorted(glob.glob(f"{pairs}/*.npz")); idx = np.array([int(os.path.basename(f)[:5]) for f in files]); src = np.array([P[i]["src"] for i in idx])

def pnp(a, b, keep, dep, al, vm):          # a: DVR points (corner coordinates, render scale), b: render pixel indices
    ai = np.floor(a).astype(int); inb = (ai[:, 0] >= 0) & (ai[:, 0] < RW) & (ai[:, 1] >= 0) & (ai[:, 1] < RH)
    dd = dep[b[:, 1], b[:, 0]]; k = keep & inb & (al[b[:, 1], b[:, 0]] > 229) & (dd > 0.3) & (dd < 200)
    k[k] &= qvalid[ai[k, 1], ai[k, 0]]; a, b, dd = a[k], b[k], dd[k]
    if len(a) < 12: return None
    xc = np.c_[(b[:, 0] - Kr[0, 2]) / Kr[0, 0], (b[:, 1] - Kr[1, 2]) / Kr[1, 1], np.ones(len(b))] * dd[:, None]
    X = (np.linalg.inv(vm) @ np.c_[xc, np.ones(len(xc))].T).T[:, :3]; uv = a / s - 0.5
    ok, rv, tv, inl = cv2.solvePnPRansac(X, uv, Kfull, None, iterationsCount=2000, reprojectionError=4.0, flags=cv2.SOLVEPNP_SQPNP)
    if not ok or inl is None or len(inl) < 12: return None
    inl = inl[:, 0]; rv, tv = cv2.solvePnPRefineLM(X[inl], uv[inl], Kfull, None, rv, tv); Rw = cv2.Rodrigues(rv)[0]
    return Rot.from_matrix(Rw.T), -Rw.T @ tv[:, 0], len(inl)

res = {}
for name, d in runs.items():
    inl0, k, dev0 = np.zeros(len(idx)), np.full(len(idx), np.nan), np.full(len(idx), np.nan)
    for n, (f, i) in enumerate(zip(files, idx)):
        z = np.load(f); y = None if name == "mast3r" else (np.load(f"{d}/{os.path.basename(f)}") if os.path.exists(f"{d}/{os.path.basename(f)}") else False)
        if y is False: continue
        ans = []
        for v in range(2):
            if y is None: a, b = z[f"a{v}"].astype(float) + 0.5, z[f"b{v}"].astype(int); keep = np.ones(len(a), bool)
            else: a, b = y[f"a{v}"].astype(float), y["b"].astype(int); keep = (y[f"conf{v}"] > 0.1) & (y[f"cyc{v}"] < 3.0)
            ans.append(pnp(a, b, keep, z["dep"][v], z["al"][v], z["vm"][v]))
        c = np.array(P[i]["pos"]); R = Rot.from_quat(P[i]["quat"])
        if ans[0] is not None:
            inl0[n] = ans[0][2]; dev0[n] = np.linalg.norm(ans[0][1] - c)
            plaus = dev0[n] < 3.0 and np.degrees((ans[0][0].inv() * R).magnitude()) < 20
            if not plaus: inl0[n] = 0
            if plaus and ans[0][2] >= MIN_INL and ans[1] is not None and ans[1][2] >= MIN_INL: k[n] = np.linalg.norm(ans[1][1] - ans[0][1]) / PROBE
    res[name] = dict(inl=inl0, k=k, dev=dev0)

def row(name, m):
    r = res[name]; sol = r["inl"][m] >= MIN_INL; km = r["k"][m]; meas = km < KMAX
    kk = km[~np.isnan(km)]
    return f"  {name:10s} solved {sol.sum():5d} ({sol.mean()*100:3.0f}%)  k measured {len(kk):5d}  k p50 {np.median(kk) if len(kk) else float('nan'):.2f}  position measured (k<{KMAX}) {meas.sum():5d} ({meas.mean()*100:3.0f}%)  inliers p50 {np.median(r['inl'][m][sol]) if sol.any() else 0:.0f}"
groups = [("all", np.ones(len(idx), bool))] + [(t, src == t) for t in ("ba", "ba-fill", "takeoff") if (src == t).any()]
for rg in filter(None, os.environ.get("RANGES", "").split(",")):
    a, b = map(int, rg.split("-")); groups.append((f"#{a}-#{b}", (idx >= a) & (idx <= b)))
for title, m in groups:
    print(f"{title}: {m.sum()} frames")
    for name in res: print(row(name, m))
names = list(res)
if len(names) == 2:
    A, B = (res[n]["k"] < KMAX for n in names); sa, sb = (res[n]["inl"] >= MIN_INL for n in names)
    print(f"position measured by both {int((A & B).sum())}, only {names[0]} {int((A & ~B).sum())}, only {names[1]} {int((~A & B).sum())}, neither {int((~A & ~B).sum())}")
    print(f"solved by both {int((sa & sb).sum())}, only {names[0]} {int((sa & ~sb).sum())}, only {names[1]} {int((~sa & sb).sum())}, neither {int((~sa & ~sb).sum())}")
    both = A & B
    if both.any(): print(f"where both measure: the two answers differ by p50 {np.nanmedian(np.abs(res[names[0]]['dev'][both] - res[names[1]]['dev'][both]))*100:.1f} cm in their distance to the render pose")
np.savez(os.environ.get("OUT", "probe_eval.npz"), idx=idx, src=src, **{f"{n}_{k}": v for n, r in res.items() for k, v in r.items()})
