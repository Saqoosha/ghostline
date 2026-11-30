"""Matcher comparison, step 2 (pip install git+https://github.com/cvg/FlexGlue): FlexGlue on the pairs dumped by flex_pairs.py: a grid of points on the render (which has depth) -> where each is in the
DVR frame. One-sided mode, so nothing is detected in the blurred DVR picture.
usage: flex_run.py <pairs dir> <out dir> [tag]    env: REFINE=1 (RoMa v2 refiner), GRID (4 px), RES (descriptor size; had no effect when tried - the descriptor is called directly)"""
import sys, os, glob, time, numpy as np, torch
from flexglue import FlexGlue
pairs, out = sys.argv[1], sys.argv[2]; os.makedirs(out, exist_ok=True)
dev = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
REFINE, RES, GRID = os.environ.get("REFINE") == "1", int(os.environ.get("RES", 512)), int(os.environ.get("GRID", 4))
kw = dict(refine=REFINE, describe_resize=(RES, RES), max_distance_px=None, filter_threshold=0.0)   # keep everything; the checks are applied afterwards
if dev != "cuda": kw["mp"] = None                      # float32 off CUDA
m = FlexGlue(**kw).eval().to(dev)
print("device", dev, "refine", REFINE, "res", RES, "grid", GRID, flush=True)
T = []
for f in sorted(glob.glob(f"{pairs}/*.npz")):
    z = np.load(f); rgb, q = z["rgb"], z["q"]; h, w = rgb.shape[:2]
    ys, xs = np.mgrid[GRID // 2:h:GRID, GRID // 2:w:GRID]; b = np.c_[xs.ravel(), ys.ravel()]          # render pixel indices
    im = lambda a: torch.tensor(a, dtype=torch.float32, device=dev).permute(2, 0, 1) / 255
    t = time.time()
    with torch.no_grad():
        i0 = m.descriptor.describe(im(rgb)[None]); i1 = m.descriptor.describe(im(q)[None])
        i0["image"] = im(rgb)[None]; i1["image"] = im(q)[None]
        i0["keypoints"] = torch.tensor(b + 0.5, dtype=torch.float32, device=dev)[None]              # corner convention: pixel centre at +0.5
        p = m.match(i0, i1)
        a = p["p2d0_i1"][0].float().cpu().numpy(); conf = p["confidence0"][0].float().cpu().numpy()
        cyc = p["cycle_error0"][0].float().cpu().numpy() if "cycle_error0" in p else np.zeros(len(a), np.float32)  # cycle_error0 is only returned with max_distance_px set; with None (as here) cyc is all 0 and the CYC test passes everything
        cov = float(p["covisibility_score"].reshape(-1)[0])
    if dev == "mps": torch.mps.synchronize()
    T.append(time.time() - t)
    np.savez_compressed(f"{out}/{os.path.basename(f)}", a=a.astype(np.float32), b=b.astype(np.int16), conf=conf.astype(np.float32), cyc=cyc.astype(np.float32), cov=cov)
    if len(T) % 50 == 0: print(len(T), f"{np.median(T)*1000:.0f} ms/pair", flush=True)
print(f"{len(T)} pairs, p50 {np.median(T[2:])*1000:.0f} ms per pair on {dev}")
