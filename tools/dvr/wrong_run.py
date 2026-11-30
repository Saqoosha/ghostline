"""Wrong-place test, step 2 (pip install git+https://github.com/cvg/FlexGlue): match each render (at the live answer's pose) to the cell's picture with
FlexGlue and write what a relocalization check could read: the covisibility score, the matches kept, the PnP inliers
and how far the PnP answer lands from the pose that was rendered.
usage: wrong_run.py <pairs dir> <out.json>    env: GRID (8)"""
import sys, os, glob, json, time, numpy as np, torch, cv2
from scipy.spatial.transform import Rotation as Rot
from flexglue import FlexGlue
pairs, outj = sys.argv[1], sys.argv[2]; dev = "cuda"; GRID = int(os.environ.get("GRID", 8))
m = FlexGlue(max_distance_px=None, filter_threshold=0.0).eval().to(dev); rows = []; T = []
im = lambda a: torch.tensor(a, dtype=torch.float32, device=dev).permute(2, 0, 1) / 255
for f in sorted(glob.glob(f"{pairs}/*.npz")):
    z = np.load(f); q, rgb, dep, al, vm, K = z["q"], z["rgb"], z["dep"], z["al"], z["vm"], z["K"]; h, w = q.shape[:2]
    ys, xs = np.mgrid[GRID // 2:h:GRID, GRID // 2:w:GRID]; b = np.c_[xs.ravel(), ys.ravel()]
    torch.cuda.synchronize(); t = time.time()
    with torch.no_grad():
        i0 = m.descriptor.describe(im(rgb)[None]); i1 = m.descriptor.describe(im(q)[None]); i0["image"], i1["image"] = im(rgb)[None], im(q)[None]
        i0["keypoints"] = torch.tensor(b + 0.5, dtype=torch.float32, device=dev)[None]; p = m.match(i0, i1)
        a = p["p2d0_i1"][0].float().cpu().numpy(); conf = p["confidence0"][0].float().cpu().numpy()
        cyc = p["cycle_error0"][0].float().cpu().numpy() if "cycle_error0" in p else np.zeros(len(b), np.float32); cov = float(p["covisibility_score"].reshape(-1)[0])
    torch.cuda.synchronize(); T.append(time.time() - t)
    dd = dep[b[:, 1], b[:, 0]]; ai = np.floor(a).astype(int)
    geo = (al[b[:, 1], b[:, 0]] > 229) & (dd > 0.3) & (dd < 200) & (ai[:, 0] >= 0) & (ai[:, 0] < w) & (ai[:, 1] >= 0) & (ai[:, 1] < h)
    keep = geo & (conf > 0.1) & (cyc < 3.0); inl, dpos, drot = 0, 99.0, 180.0
    if keep.sum() >= 12:
        bb, d2 = b[keep], dd[keep]; xc = np.c_[(bb[:, 0] - K[0, 2]) / K[0, 0], (bb[:, 1] - K[1, 2]) / K[1, 1], np.ones(len(bb))] * d2[:, None]
        X = (np.linalg.inv(vm) @ np.c_[xc, np.ones(len(xc))].T).T[:, :3]; uv = a[keep] - 0.5
        try: ok, rv, tv, il = cv2.solvePnPRansac(X, uv, K, None, iterationsCount=2000, reprojectionError=4.0, flags=cv2.SOLVEPNP_SQPNP)
        except cv2.error: ok, il = False, None        # SQPnP refuses points bunched in one spot: no answer
        if ok and il is not None and len(il) >= 6:
            Rw = cv2.Rodrigues(rv)[0]; C = -Rw.T @ tv[:, 0]; inl = int(len(il))
            dpos = float(np.linalg.norm(C - z["pos"])); drot = float(np.degrees((Rot.from_matrix(Rw.T).inv() * Rot.from_quat(z["quat"])).magnitude()))
    name = os.path.basename(f)[:-4]; hid, cell, fr = name.rsplit("_", 2)
    rows.append(dict(heat=hid, cell=cell, frame=int(fr), dist=float(z["dist"]), speed=float(z["speed"]), live_inl=float(z["live_inl"]), cov=cov,
                     grid=int(geo.sum()), keep=int(keep.sum()), conf_mean=float(conf[geo].mean()) if geo.any() else 0.0, inl=inl, dpos=dpos, drot=drot))
    if len(rows) % 500 == 0: print(len(rows), f"{np.median(T)*1000:.0f} ms/pair", flush=True)
json.dump(rows, open(outj, "w")); print(len(rows), "pairs,", f"{np.median(T)*1000:.0f} ms per pair")
