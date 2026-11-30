"""Matcher comparison, step 3: same PnP and the same yardsticks for every matcher on the same render/DVR pairs.
Independent: relative rotation between consecutive frames against the blackbox gyro.
For reference: distance to the bundle-adjusted pose (built from MASt3R matches, so it favours MASt3R).
usage: flex_eval.py <flight dir> <pairs dir> name=<matches dir> ...    (name "mast3r" reads a/b from the pairs themselves)"""
import sys, os, glob, json, numpy as np, cv2
from scipy.spatial.transform import Rotation as Rot
D, pairs = sys.argv[1], sys.argv[2]; runs = dict(a.split("=", 1) for a in sys.argv[3:])
cam = json.load(open(f"{D}/dvr_pinhole.mp4.json")); W, H = cam["width"], cam["height"]; RW = 512; s = RW / W; RH = int(round(H * s))
Kfull = np.array([[cam["fx"], 0, cam["cx"]], [0, cam["fy"], cam["cy"]], [0, 0, 1]]); Kr = Kfull * [[s], [s], [1]]
fk = cam["source_fisheye"]; Kf = np.array([[fk["fx"], 0, fk["cx"]], [0, fk["fy"], fk["cy"]], [0, 0, 1]])
m1, m2 = cv2.fisheye.initUndistortRectifyMap(Kf, np.array(fk["k"]), np.eye(3), Kfull, (W, H), cv2.CV_16SC2)
osd = np.full((H, W), 255, np.uint8); osd[:82] = 0; osd[632:] = 0
qvalid = cv2.resize((cv2.erode(cv2.remap(osd, m1, m2, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0), np.ones((9, 9), np.uint8)) > 0).astype(np.uint8), (RW, RH), interpolation=cv2.INTER_NEAREST) > 0
J = json.load(open(f"{D}/poses60.json")); P = J["poses"]; fps = J["fps"]
S = json.load(open(f"{D}/imu_sync.json")); Rbc = np.array(S["R_body_from_cam"])
bb = np.genfromtxt(f"{D}/blackbox.csv", delimiter=",", names=True); tb = (bb["time"] - bb["time"][0]) / 1e6
gy = np.radians(np.c_[bb["gyroADC0"], bb["gyroADC1"], bb["gyroADC2"]])
# The stored sync is coarse for a per-frame yardstick: refit the time offset, mounting rotation and gyro scale against the
# solved orientation of the whole flight (d05: -0.032 s, 0.11 deg from imu_sync.json, scale 0.987; residual p50 0.30 deg per frame)
_cs = np.cumsum(np.r_[np.zeros((1, 3)), gy[:-1] * np.diff(tb)[:, None]], axis=0)
_ii = np.array([i for i in range(len(P) - 1) if P[i]["src"] == "ba" and P[i + 1]["src"] == "ba" and tb[0] + 0.2 < i / fps - 0.1 and (i + 1) / fps < tb[-1] - 0.2])
_R = Rot.from_quat([p["quat"] for p in P]); _rel = (_R[_ii].inv() * _R[_ii + 1]).as_rotvec(); _best = None
for _off in np.arange(-0.080, -0.010, 0.001):
    _g = np.c_[[np.interp((_ii + 1) / fps + _off, tb, _cs[:, k]) - np.interp(_ii / fps + _off, tb, _cs[:, k]) for k in range(3)]].T
    _U, _, _Vt = np.linalg.svd(_g.T @ _rel); _E = np.eye(3); _E[2, 2] = np.sign(np.linalg.det(_U @ _Vt)); _Rf = _U @ _E @ _Vt
    _k = (_g * (_rel @ _Rf.T)).sum() / (_rel ** 2).sum(); _e = np.median(np.linalg.norm(_g - _k * _rel @ _Rf.T, axis=1))
    if _best is None or _e < _best[0]: _best = (_e, _off, _Rf, _k)
_, OFF, Rbc, _k = _best; gy = gy / _k; print(f"gyro fit: offset {OFF:+.3f} s, scale {_k:.4f}, residual p50 {np.degrees(_best[0]):.2f} deg per frame")

def gyro_rel(i):            # body rotation from frame i to i+1, integrated at 1 kHz
    a, b = np.searchsorted(tb, [i / fps + OFF, (i + 1) / fps + OFF]); R = Rot.identity()
    for k in range(a, b): R = R * Rot.from_rotvec(gy[k] * (tb[k + 1] - tb[k]))
    return R
def cam_rel(Ri, Rj): return Rot.from_matrix(Rbc) * (Ri.inv() * Rj) * Rot.from_matrix(Rbc).inv()   # world-from-camera at i, i+1 -> body i from body i+1
ang = lambda R: np.degrees(np.linalg.norm(R.as_rotvec()))
q = lambda x: f"p50 {np.percentile(x, 50):6.2f}  p90 {np.percentile(x, 90):6.2f}" if len(x) else "-"

files = sorted(glob.glob(f"{pairs}/*.npz")); idx = [int(os.path.basename(f)[:5]) for f in files]
print(f"{len(files)} pairs, {sum(1 for i in idx if i + 1 in set(idx))} consecutive")
ba = {i: Rot.from_quat(P[i]["quat"]) for i in idx}
e = [ang(gyro_rel(i).inv() * cam_rel(ba[i], ba[i + 1])) for i in idx if i + 1 in ba]
print(f"{'bundle-adjusted pose':28s} gyro: {q(e)} deg per frame      (sanity: the convention is right if this is small)")
rate = [ang(gyro_rel(i)) for i in idx if i + 1 in ba]; print(f"{'  (rotation per frame)':28s}       {q(rate)} deg")

for name, d in runs.items():
    pose, n_m, n_in, rp = {}, [], [], []
    for f, i in zip(files, idx):
        z = np.load(f); dep, al, vm = z["dep"], z["al"], z["vm"]
        if name == "mast3r": a, b = z["a"].astype(float) + 0.5, z["b"].astype(int); keep = np.ones(len(a), bool)       # a in corner coordinates
        else:
            g = f"{d}/{os.path.basename(f)}"
            if not os.path.exists(g): continue
            y = np.load(g); a, b = y["a"].astype(float), y["b"].astype(int)
            keep = (y["conf"] > float(os.environ.get("CONF", 0.1))) & (y["cyc"] < float(os.environ.get("CYC", 3.0)))
        ai = np.floor(a).astype(int); inb = (ai[:, 0] >= 0) & (ai[:, 0] < RW) & (ai[:, 1] >= 0) & (ai[:, 1] < RH)
        dd = dep[b[:, 1], b[:, 0]]; k = keep & inb & (al[b[:, 1], b[:, 0]] > 229) & (dd > 0.3) & (dd < 200)
        k[k] &= qvalid[ai[k, 1], ai[k, 0]]; a, b, dd = a[k], b[k], dd[k]; n_m.append(len(a))
        if len(a) < 12: continue
        xc = np.c_[(b[:, 0] - Kr[0, 2]) / Kr[0, 0], (b[:, 1] - Kr[1, 2]) / Kr[1, 1], np.ones(len(b))] * dd[:, None]
        X = (np.linalg.inv(vm) @ np.c_[xc, np.ones(len(xc))].T).T[:, :3]; uv = a / s - 0.5
        ok, rv, tv, inl = cv2.solvePnPRansac(X, uv, Kfull, None, iterationsCount=2000, reprojectionError=4.0, flags=cv2.SOLVEPNP_SQPNP)
        if not ok or inl is None or len(inl) < 12: continue
        inl = inl[:, 0]; rv, tv = cv2.solvePnPRefineLM(X[inl], uv[inl], Kfull, None, rv, tv)
        Rw = cv2.Rodrigues(rv)[0]; pose[i] = (Rot.from_matrix(Rw.T), -Rw.T @ tv[:, 0]); n_in.append(len(inl))
        pr = cv2.projectPoints(X[inl], rv, tv, Kfull, None)[0][:, 0]; rp.append(np.sqrt(((pr - uv[inl]) ** 2).sum(1).mean()))
    dpos = [np.linalg.norm(pose[i][1] - np.array(P[i]["pos"])) * 100 for i in pose]; drot = [ang(ba[i].inv() * pose[i][0]) for i in pose]
    e = [ang(gyro_rel(i).inv() * cam_rel(pose[i][0], pose[i + 1][0])) for i in pose if i + 1 in pose]
    rel = [np.linalg.norm((pose[i + 1][1] - pose[i][1]) - (np.array(P[i + 1]["pos"]) - np.array(P[i]["pos"]))) * 100 for i in pose if i + 1 in pose]
    print(f"\n{name}: solved {len(pose)}/{len(files)}, matches p50 {np.median(n_m):.0f}, inliers p50 {np.median(n_in):.0f} ({np.median(n_in)/max(np.median(n_m),1)*100:.0f}%), reprojection RMS p50 {np.median(rp):.2f} px")
    print(f"  {'vs gyro (independent)':26s} {q(e)} deg per frame   ({len(e)} pairs)")
    print(f"  {'vs BA pose: position':26s} {q(dpos)} cm")
    print(f"  {'vs BA pose: rotation':26s} {q(drot)} deg")
    print(f"  {'step i->i+1 vs BA step':26s} {q(rel)} cm")
