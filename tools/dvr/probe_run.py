"""Matcher comparison on hard frames, step 2 (pip install git+https://github.com/cvg/FlexGlue): FlexGlue on the two renders of each frame dumped by probe_pairs.py.
usage: probe_run.py <pairs dir> <out dir>    env: GRID (render query pitch in px, 4)"""
import sys, os, glob, time, numpy as np, torch
from flexglue import FlexGlue
pairs, out = sys.argv[1], sys.argv[2]; os.makedirs(out, exist_ok=True)
dev = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
GRID = int(os.environ.get("GRID", 4)); kw = dict(max_distance_px=None, filter_threshold=0.0)
if dev != "cuda": kw["mp"] = None
m = FlexGlue(**kw).eval().to(dev); T = []
im = lambda a: torch.tensor(a, dtype=torch.float32, device=dev).permute(2, 0, 1) / 255
for f in sorted(glob.glob(f"{pairs}/*.npz")):
    z = np.load(f); q, rgb = z["q"], z["rgb"]; h, w = q.shape[:2]; o = {}
    ys, xs = np.mgrid[GRID // 2:h:GRID, GRID // 2:w:GRID]; b = np.c_[xs.ravel(), ys.ravel()]
    with torch.no_grad():
        i1 = m.descriptor.describe(im(q)[None]); i1["image"] = im(q)[None]
        for v in range(len(rgb)):
            if dev == "cuda": torch.cuda.synchronize()
            t = time.time()
            i0 = m.descriptor.describe(im(rgb[v])[None]); i0["image"] = im(rgb[v])[None]
            i0["keypoints"] = torch.tensor(b + 0.5, dtype=torch.float32, device=dev)[None]
            p = m.match(i0, i1)
            o[f"a{v}"] = p["p2d0_i1"][0].float().cpu().numpy(); o[f"conf{v}"] = p["confidence0"][0].float().cpu().numpy()
            o[f"cyc{v}"] = p["cycle_error0"][0].float().cpu().numpy() if "cycle_error0" in p else np.zeros(len(b), np.float32)  # cycle_error0 is only returned with max_distance_px set; with None (as here) cyc is all 0 and the CYC test passes everything
            o[f"cov{v}"] = float(p["covisibility_score"].reshape(-1)[0])
            if dev == "cuda": torch.cuda.synchronize()
            T.append(time.time() - t)
    np.savez_compressed(f"{out}/{os.path.basename(f)}", b=b.astype(np.int16), **o)
    if len(T) % 800 == 0: print(len(T) // 2, f"{np.median(T)*1000:.0f} ms/pair", flush=True)
print(f"{len(T)//2} frames, p50 {np.median(T[4:])*1000:.0f} ms per pair on {dev} (render side described each time, DVR side once)")
