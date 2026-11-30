"""Wrong-place test, step 1 (mastenv, with gsplat): from a race day's live answers, take answers on the course line
("right") and answers far off it ("wrong": the tracker locked onto another place and kept going), render the scan at
each answer's pose and save it next to the cell's picture as the tracker saw it. A check that tells the two apart could
reject a wrong relocalization.
usage: wrong_pairs.py scene.ply map.npz cam.json track.json out_dir heat_dir...   (heat_dir: <cell>.mp4 + relay.json)
env: NR (80) right and NW (150) wrong answers per cell, RIGHT (2 m), WRONG (8 m), NEAR (1.0)"""
import json, sys, os, numpy as np, torch, cv2
from plyfile import PlyData
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from frustum import rasterize_culled
from scipy.spatial.transform import Rotation as Rot
dev = "cuda"; ply, mapf, camj, trackj, out = sys.argv[1:6]; heats = sys.argv[6:]; os.makedirs(f"{out}/pairs", exist_ok=True)
NR, NW, RIGHT, WRONG, NEAR = int(os.environ.get("NR", 80)), int(os.environ.get("NW", 150)), float(os.environ.get("RIGHT", 2)), float(os.environ.get("WRONG", 8)), float(os.environ.get("NEAR", 1.0))
m = np.load(mapf); K = m["K"].astype(float); RW, RH = [int(v) for v in m["size"]]
TJ = json.load(open(trackj)); line = np.array(TJ["track"])[:, [0, 2]]; print("launch:", TJ.get("launch"))
pad = np.array(TJ["launch"]["pos"])[[0, 2]] if isinstance(TJ.get("launch"), dict) and "pos" in TJ["launch"] else np.array([1e9, 1e9])
v = PlyData.read(ply)["vertex"].data; v = v[1 / (1 + np.exp(-v["opacity"])) >= 0.1]
T = lambda a: torch.tensor(a, dtype=torch.float32, device=dev)
means, quats = T(np.c_[v["x"], v["y"], v["z"]]), T(np.c_[v["rot_0"], v["rot_1"], v["rot_2"], v["rot_3"]])
scales, opac = torch.exp(T(np.c_[v["scale_0"], v["scale_1"], v["scale_2"]])), torch.sigmoid(T(v["opacity"]))
sh0 = np.c_[v["f_dc_0"], v["f_dc_1"], v["f_dc_2"]][:, None, :]
nrest = sum(1 for n in v.dtype.names if n.startswith("f_rest_")) // 3
rest = np.stack([np.c_[[v[f"f_rest_{c*nrest+k}"] for k in range(min(nrest, 3))]].T for c in range(3)], axis=2) if nrest >= 3 else np.zeros((len(v), 0, 3))
colors = T(np.concatenate([sh0, rest], axis=1)[:, :4]); SHD = 1 if colors.shape[1] >= 4 else 0
print(f"{len(v):,} splats, SH degree {SHD}, render {RW}x{RH}", flush=True)
c = json.load(open(camj)); f = c["source_fisheye"]; W, H = c["width"], c["height"]
Kf = np.array([[f["fx"], 0, f["cx"]], [0, f["fy"], f["cy"]], [0, 0, 1]])
mx, my = cv2.fisheye.initUndistortRectifyMap(Kf, np.array(f["k"]), np.eye(3), K, (RW, RH), cv2.CV_32FC1)      # as rt_track.py's Stream, for a cell on its own
def w2c(R, p): M = np.eye(4); M[:3, :3] = R.as_matrix().T; M[:3, 3] = -M[:3, :3] @ p; return M
rng = np.random.default_rng(0); n = 0; tally = {}
for hd in heats:
    J = json.load(open(f"{hd}/relay.json")); hid = J["id"]
    for cell, ans in J["answers"].items():
        if not ans or not os.path.exists(f"{hd}/{cell}.mp4"): continue
        A = np.array(ans, float); cap = cv2.VideoCapture(f"{hd}/{cell}.mp4"); N = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); cw, ch = int(cap.get(3)), int(cap.get(4))
        c0 = json.load(open(f"{hd}/race.json"))["start"]    # the clip's frame 0: heat start - 3 s, clipped to the recording (night_heats.py)
        fi = np.round((A[:, 0] - c0) / 1000 * 30).astype(int); d = np.linalg.norm(A[:, None, [1, 3]] - line[None], axis=2).min(1)
        # flying answers only (3-60 m/s over the neighbours within 0.5 s), as daysfm/plan.py: on the pad a right answer is 24 m off the line
        t = A[:, 0] / 1000; sp = np.zeros(len(A))
        for j in range(len(A)):
            lo, hi = max(j - 3, 0), min(j + 3, len(A) - 1)
            if t[hi] - t[lo] > 0.02 and t[hi] - t[lo] < 0.5: sp[j] = np.linalg.norm(A[hi, 1:4] - A[lo, 1:4]) / (t[hi] - t[lo])
        fly = (sp > 3) & (sp < 60) & (np.linalg.norm(A[:, [1, 3]] - pad, axis=1) > 6)
        ok = (fi >= 30) & (fi < N - 1) & fly
        pick = np.r_[rng.permutation(np.nonzero(ok & (d < RIGHT))[0])[:NR], rng.permutation(np.nonzero(ok & (d > WRONG))[0])[:NW]]
        tally[f"{hid}/{cell} {J['cells'].get(cell, '')}"] = (int((ok & (d < RIGHT)).sum()), int((ok & (d > WRONG)).sum()), float(np.median(d[ok])) if ok.any() else -1)
        for j in sorted(pick, key=lambda j: fi[j]):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(fi[j])); okf, fr = cap.read()
            if not okf or fr.std() < 8: continue          # no picture in the cell (grey before the feed starts)
            qimg = cv2.cvtColor(cv2.remap(fr, mx * cw / W, my * ch / H, cv2.INTER_LINEAR), cv2.COLOR_BGR2RGB)
            R, p = Rot.from_quat(A[j, 4:8]), A[j, 1:4]; vm = w2c(R, p)
            with torch.no_grad():
                o, a, _ = rasterize_culled(means, quats, scales, opac, colors, T(vm[None]), T(K[None]), RW, RH, sh_degree=SHD, render_mode="RGB+ED", near_plane=NEAR)
            np.savez_compressed(f"{out}/pairs/{hid}_{cell}_{int(fi[j]):05d}.npz", q=qimg, rgb=(o[0, ..., :3].clamp(0, 1) * 255).byte().cpu().numpy(),
                                dep=o[0, ..., 3].cpu().numpy().astype(np.float32), al=(a[0, ..., 0] * 255).byte().cpu().numpy(), vm=vm, K=K,
                                dist=d[j], speed=sp[j], live_inl=A[j, 8], pos=p, quat=A[j, 4:8])
            n += 1
        print(f"{hid} {cell}: {tally[f'{hid}/{cell} ' + J['cells'].get(cell, '')]}  (right, wrong, median m off the line)", flush=True)
print(n, "pairs")
