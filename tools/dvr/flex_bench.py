"""How fast can FlexGlue go for the live tracker? Times the one-sided match (grid on the render -> DVR) on a CUDA GPU for
batch 1 and 4, 9/6/3 layers, two query pitches, with and without torch.compile, and writes matches for the reduced
variants so flex_eval.py can score them.
usage: flex_bench.py <pairs dir from flex_pairs.py> <out prefix>     env: N (pairs to time, 80)"""
import sys, os, glob, time, numpy as np, torch
from flexglue import FlexGlue
pairs, outp = sys.argv[1], sys.argv[2]; dev = "cuda"; N = int(os.environ.get("N", 80))
files = sorted(glob.glob(f"{pairs}/*.npz")); Z = [np.load(f) for f in files[:N]]
im = lambda a: torch.tensor(a, dtype=torch.float32, device=dev).permute(2, 0, 1) / 255
R = [im(z["rgb"]) for z in Z]; Q = [im(z["q"]) for z in Z]; h, w = Z[0]["q"].shape[:2]
def grid(g):
    ys, xs = np.mgrid[g // 2:h:g, g // 2:w:g]; return np.c_[xs.ravel(), ys.ravel()]
def run(m, B, g, n=N):
    b = grid(g); kp = torch.tensor(b + 0.5, dtype=torch.float32, device=dev)[None].expand(B, -1, -1).contiguous(); td, tm = [], []
    for s in range(0, n - B + 1, B):
        r, q = torch.stack(R[s:s + B]), torch.stack(Q[s:s + B])
        torch.cuda.synchronize(); t = time.time()
        with torch.no_grad():
            i0 = m.descriptor.describe(r); i1 = m.descriptor.describe(q); i0["image"], i1["image"] = r, q; i0["keypoints"] = kp
            torch.cuda.synchronize(); t1 = time.time()
            p = m.match(i0, i1); a = p["p2d0_i1"].float(); c = p["confidence0"].float()
        torch.cuda.synchronize(); td.append(t1 - t); tm.append(time.time() - t1)
    k = 3 if len(td) > 6 else 0
    return np.median(td[k:]) * 1000, np.median(tm[k:]) * 1000, len(b)
print(f"{len(Z)} pairs, {w}x{h}, {torch.cuda.get_device_name(0)}")
print(f"{'layers':>6} {'batch':>5} {'grid':>4} {'queries':>7} {'compile':>7} | {'describe':>8} {'match':>7} {'total':>7} ms per batch | {'per pair':>8}")
for L in (9, 6, 3):
    for comp in (False, True):
        m = FlexGlue(n_layers=L, max_distance_px=None, filter_threshold=0.0).eval().to(dev)
        if comp:
            try: m = m.compile(mode="reduce-overhead") or m
            except Exception as e: print("compile failed:", str(e)[:120]); continue
        for B in (1, 4):
            for g in (4, 8):
                try:
                    if comp: run(m, B, g, n=min(N, 6 * B))                # warm up: the first calls of each shape compile
                    d, t, nq = run(m, B, g)
                    print(f"{L:6d} {B:5d} {g:4d} {nq:7d} {str(comp):>7} | {d:8.1f} {t:7.1f} {d + t:7.1f}              | {(d + t) / B:8.1f}", flush=True)
                except Exception as e: print(f"{L} layers, batch {B}, grid {g}, compile {comp}: failed: {str(e)[:160]}", flush=True)
        del m; torch.cuda.empty_cache()
# matches of the reduced variants on every pair, for flex_eval.py
for L in (6, 3):
    m = FlexGlue(n_layers=L, max_distance_px=None, filter_threshold=0.0).eval().to(dev); out = f"{outp}_L{L}"; os.makedirs(out, exist_ok=True); b = grid(8)
    for f in files:
        z = np.load(f)
        with torch.no_grad():
            i0 = m.descriptor.describe(im(z["rgb"])[None]); i1 = m.descriptor.describe(im(z["q"])[None]); i0["image"], i1["image"] = im(z["rgb"])[None], im(z["q"])[None]
            i0["keypoints"] = torch.tensor(b + 0.5, dtype=torch.float32, device=dev)[None]; p = m.match(i0, i1)
        np.savez_compressed(f"{out}/{os.path.basename(f)}", a=p["p2d0_i1"][0].float().cpu().numpy(), b=b.astype(np.int16), conf=p["confidence0"][0].float().cpu().numpy(),
                            cyc=(p["cycle_error0"][0].float().cpu().numpy() if "cycle_error0" in p else np.zeros(len(b), np.float32)), cov=float(p["covisibility_score"].reshape(-1)[0]))
    print("wrote", out)
