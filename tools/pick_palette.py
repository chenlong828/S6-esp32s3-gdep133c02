#!/usr/bin/env python3
"""重新选 64 色：在"已实测可达"的候选配方色里做加权 k-medoids。

为什么不用最远点采样：最远点只保证"覆盖候选池"，不保证"覆盖图像要用到的颜色"。
实测证据（2026-12-05）：P64C 的 64 个色在 DSCF1226 上前 8 名占了 76% 的像素，
后 24 名合计 1.3%，红/黄两张图上用色率是 0% —— 名额被中间调的近似色浪费了。

做法：
  1. 候选池 = cards/A2.json 的 256 格 → 176 个不同配方（prior+table+pll+code），
     颜色取 out/probe/CA2/cells.json 里同配方的实测中位色（A2 与 CP64C 复测一致，中位 2.8ΔE）。
  2. 目标分布 = images/ 下的照片（缩略采样），代表"实际会显示的图"。
  3. 强制保留 6 个原生态（白/黑/红/黄/蓝/绿）——它们就是色域的角。
  4. k-medoids：最小化 Σ 样本到最近选中色的距离²；每轮把最差的名额换掉。
  5. 去重：任意两色 ΔE < 2.5 不许同时入选。

用法：
  ./.venv/bin/python tools/pick_palette.py                       # 默认：全部照片
  ./.venv/bin/python tools/pick_palette.py --images images/DSCF1226.jpeg ...
  ./.venv/bin/python tools/pick_palette.py --n 64 --out cards/P64D.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dither as D  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- 候选池
def build_pool() -> list[dict]:
    a2 = json.load(open(ROOT / "cards/A2.json"))
    segs = a2["segments"]
    rgb = np.array(json.load(open(ROOT / "out/probe/CA2/cells.json"))["cells"], np.float32)
    groups: dict[tuple, list[np.ndarray]] = {}
    for c in a2["cells"]:
        s = segs[c["seg"]]
        key = (c["prior"], s.get("table"), int(s.get("pll", 2)), c["code"])
        groups.setdefault(key, []).append(rgb[c["r"], c["c"]])
    pool = []
    for key, vals in groups.items():
        m = np.median(np.stack(vals), 0)
        lab = D.rgb_to_lab(m[None, :].astype(np.float32))[0]
        pool.append({"recipe": key, "rgb": m.astype(np.float32), "lab": lab,
                     "n_dup": len(vals)})
    # 同一配方在多个照片里测到的差异（漂移），用于打分时降权
    for p in pool:
        vals = np.stack(groups[p["recipe"]])
        if len(vals) > 1:
            labs = D.rgb_to_lab(vals.astype(np.float32))
            p["drift"] = float(np.median(np.sqrt(((labs - labs.mean(0)) ** 2).sum(1))))
        else:
            p["drift"] = 0.0
    return pool


# ---------------------------------------------------------------- 目标分布
def sample_images(paths: list[Path], per_img: int = 9000, seed: int = 0) -> np.ndarray:
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    rng = np.random.default_rng(seed)
    out = []
    for p in paths:
        try:
            im = Image.open(p).convert("RGB")
        except Exception as e:
            print("skip", p, e)
            continue
        im = im.rotate(-90, expand=True) if im.height > im.width else im
        s = 160 / min(im.size)
        im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
        a = np.asarray(im, np.float32).reshape(-1, 3)
        n = min(per_img, len(a))
        out.append(a[rng.choice(len(a), n, replace=False)])
        print(f"  采样 {p.name:18s} {im.size} → {n}")
    return np.concatenate(out)


# ---------------------------------------------------------------- k-medoids
def kmedoids(X: np.ndarray, C: np.ndarray, k: int, forced: list[int],
             iters: int = 25, min_sep: float = 2.5, verbose: bool = True) -> np.ndarray:
    """X: 样本 Lab（n×3）；C: 候选 Lab（m×3）；返回选中的候选下标。

    初始化用最远点（保证覆盖候选池），再用 Lloyd 反复把每个名额挪到"该簇样本的
    最佳代表"上（这一步才会把名额从中间调挪到图像真正密集的地方）。
    """
    m = len(C)
    D2 = ((X[:, None, :] - C[None, :, :]) ** 2).sum(2)      # n×m
    sel = list(forced)
    # 最远点补满
    mind = D2[:, sel].min(1)
    while len(sel) < k:
        # 贪心：挑"加进来后样本平均最近距离² 最小"的候选
        cand_cost = np.minimum(D2, mind[:, None]).mean(0)
        cand_cost[np.isin(np.arange(m), sel)] = np.inf
        sel.append(int(cand_cost.argmin()))
        mind = np.minimum(mind, D2[:, sel[-1]])
    sel = np.array(sel, dtype=int)

    for it in range(iters):
        assign = D2[:, sel].argmin(1)
        changed = 0
        for s in range(k):
            if sel[s] in forced:
                continue
            mask = assign == s
            if mask.sum() < 8:
                continue
            cost = ((X[mask, None, :] - C[None, :, :]) ** 2).sum(2).mean(0)
            ok = np.ones(m, bool)
            for t in np.setdiff1d(sel, [sel[s]]):
                ok &= np.sqrt(((C[t] - C) ** 2).sum(1)) >= min_sep
            cost = np.where(ok, cost, np.inf)
            j = int(cost.argmin())
            if j != sel[s]:
                sel[s] = j
                changed += 1
                assign = D2[:, sel].argmin(1)
        if verbose:
            tot = D2[:, sel].min(1).mean()
            print(f"    iter {it:2d} 换 {changed:2d} 个名额，平均最近色距² {tot:7.1f}")
        if changed == 0:
            break
    return sel


# ---------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=64)
    ap.add_argument("--images", nargs="*", default=None)
    ap.add_argument("--out", default="out/calib/palette64_D.json")
    ap.add_argument("--card", default="cards/P64D.json")
    ap.add_argument("--min-sep", type=float, default=2.5)
    args = ap.parse_args()

    pool = build_pool()
    C = np.stack([p["lab"] for p in pool])
    print(f"候选池 {len(pool)} 个配方色；L* {C[:,0].min():.1f}-{C[:,0].max():.1f}，"
          f"b* {C[:,2].min():.1f}-{C[:,2].max():.1f}")

    if args.images:
        paths = [Path(p) for p in args.images]
    else:
        paths = sorted([p for p in (ROOT / "images").iterdir()
                        if p.suffix.lower() in {".jpg", ".jpeg", ".png"} and "ppt" not in p.name])
    print(f"目标分布：{len(paths)} 张图")
    X = sample_images(paths)
    X = D.rgb_to_lab(X.reshape(-1, 1, 3)).reshape(-1, 3)
    print(f"  样本 {len(X)} 个")

    # 强制保留 6 个原生态：白、黑、红、黄、蓝、绿（取池内对应目标最近的候选）
    base = {"白": (223, 219, 207), "黑": (52, 42, 59), "红": (171, 50, 44),
            "黄": (244, 222, 7), "蓝": (100, 135, 196), "绿": (98, 125, 85)}
    forced = []
    for nm, rgb in base.items():
        t = D.rgb_to_lab(np.array(rgb, np.float32)[None, :])[0]
        i = int(np.sqrt(((C - t) ** 2).sum(1)).argmin())
        forced.append(i)
        print(f"  强制 {nm} → 候选{i} 配方{pool[i]['recipe']} ΔE {np.sqrt(((C[i]-t)**2).sum()):.1f}")

    sel = kmedoids(X, C, args.n, forced, min_sep=args.min_sep)
    sel = sorted(set(int(s) for s in sel))
    while len(sel) < args.n:                       # 万一去重掉多了，补最远的
        d = np.sqrt(((C[:, None, :] - C[sel][None, :, :]) ** 2).sum(2)).min(1)
        sel.append(int(d.argmax()))
        sel = sorted(set(sel))

    pal_rgb = np.stack([pool[i]["rgb"] for i in sel]).astype(np.float32)
    pal_lab = np.stack([pool[i]["lab"] for i in sel])
    sp = D._pal_spacing(pal_lab)
    print(f"\n选中 {len(sel)} 色：最小间距 {sp.min():.2f} 中位 {np.median(sp):.1f}")
    print(f"  L* {pal_lab[:,0].min():.1f}-{pal_lab[:,0].max():.1f}  "
          f"蓝(b*<-25) {int((pal_lab[:,2]<-25).sum())}  "
          f"黄(b*>40) {int((pal_lab[:,2]>40).sum())}  红(a*>25) {int((pal_lab[:,1]>25).sum())}  "
          f"绿(a*<-15) {int((pal_lab[:,1]<-15).sum())}")
    segs = sorted({(pool[i]["recipe"][1], pool[i]["recipe"][2]) for i in sel})
    priors = sorted({pool[i]["recipe"][0] for i in sel})
    print(f"  段数 {len(segs)}（上限 28）  prior {priors}")

    # 覆盖度：对图像分布
    d = np.sqrt(((X[:, None, :] - pal_lab[None, :, :]) ** 2).sum(2)).min(1)
    print(f"  图像样本最近色距：中位 {np.median(d):.1f} p90 {np.percentile(d,90):.1f} "
          f">12ΔE 占比 {(d>12).mean()*100:.0f}%")

    out = {"name": "P64D", "source": "A2 候选池 + 图像分布加权 k-medoids",
           "n": len(sel), "palette_rgb": pal_rgb.tolist(),
           "palette_lab": pal_lab.tolist(),
           "recipes": [{"prior": pool[i]["recipe"][0], "table": pool[i]["recipe"][1],
                        "pll": pool[i]["recipe"][2], "code": pool[i]["recipe"][3],
                        "drift": round(pool[i]["drift"], 1)} for i in sel]}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    json.dump(out, open(args.out, "w"), ensure_ascii=False, indent=1)
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
