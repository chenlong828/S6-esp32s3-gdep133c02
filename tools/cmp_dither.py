#!/usr/bin/env python3
"""6 色 vs 64 色抖动对照实验。

同一张源图、同一几何（1200x1600、顺时针 90°、cover），只改调色板与抖动算法，
输出每个变体的渲染图 + 指标，用来回答一个具体问题：
    为什么 64 色抖动的图"像色块"，而 6 色抖动看起来是连续过渡？

用法：
    ./.venv/bin/python tools/cmp_dither.py                 # 全部变体
    ./.venv/bin/python tools/cmp_dither.py --only 64c_fs_ser 6c_fs_ser
    ./.venv/bin/python tools/cmp_dither.py --image images/DSCF1226.jpeg --out out/calib/cmp
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import dither as D  # noqa: E402

W, H = 1200, 1600

# name, palette, algo, kwargs, pre（预处理，可为空）
VARIANTS = [
    ("6c_nearest",     "6c",  "nearest", {}, ()),
    ("6c_fs_ser",      "6c",  "fs", dict(space="rgb", serpentine=True, clamp=True), ()),
    ("64c_nearest",    "64c", "nearest", {}, ()),
    # 真机刷上屏的那两版
    ("64c_fs_raster",  "64c", "fs", dict(space="rgb", serpentine=False, clamp=False), ()),
    ("64c_fs_lab",     "64c", "fs", dict(space="lab", serpentine=True, clamp=True), ()),
    # 把实现细节补齐
    ("64c_fs_ser",     "64c", "fs", dict(space="rgb", serpentine=True, clamp=True), ()),
    ("64c_fs_l83",     "64c", "fs", dict(space="lab", serpentine=True, clamp=True), ("l83",)),
    # 改算法
    ("64c_pairmix",    "64c", "pairmix", dict(knn=6), ()),
    ("64c_ordered",    "64c", "ordered", {}, ()),
    ("64c_fs_noise",   "64c", "fs", dict(space="rgb", serpentine=True, clamp=True, noise=6.0), ()),
    # 改输入：先把图像色域压进调色板
    ("64c_fs_gamut",   "64c", "fs", dict(space="lab", serpentine=True, clamp=True), ("gamut",)),
    ("64c_fs_wb",      "64c", "fs", dict(space="lab", serpentine=True, clamp=True), ("gamut_wb",)),
    ("64c_fs_v2",      "64c", "fs", dict(space="lab", serpentine=True, clamp=True), ("gamut_wb2",)),
    # 暗图专用：先做曝光补偿（L 幂变换）再进同一套映射
    ("64c_g45",        "64c", "fs", dict(space="lab", serpentine=True, clamp=True), ("gamma:0.45", "gamut_wb2")),
    ("6cp_g45",        "6cp", "fs", dict(space="lab", serpentine=True, clamp=True), ("gamma:0.45", "gamut_wb2")),
    ("64c_g32",        "64c", "fs", dict(space="lab", serpentine=True, clamp=True), ("gamma:0.32", "gamut_wb2")),
    # 改色数：64 里挑 16 个散得最开的
    ("16c_fs_ser",     "64c", "fs", dict(space="rgb", serpentine=True, clamp=True), ("subset16",)),
    # 用"面板实测的 6 色"重做 6 色管线（与 64 色同一套测量口径）
    ("6cp_fs_ser",     "6cp", "fs", dict(space="rgb", serpentine=True, clamp=True), ()),
    ("6cp_fs_gamut",   "6cp", "fs", dict(space="lab", serpentine=True, clamp=True), ("gamut_wb",)),
    # 新色板（A2 候选池加权重选）
    ("64d_fs_ser",     "file:out/calib/palette64_D.json", "fs", dict(space="rgb", serpentine=True, clamp=True), ()),
    ("64d_v2",         "file:out/calib/palette64_D.json", "fs", dict(space="lab", serpentine=True, clamp=True), ("gamut_wb2",)),
    ("64e_v2",         "file:out/calib/palette64_E.json", "fs", dict(space="lab", serpentine=True, clamp=True), ("gamut_wb2",)),
    # 误差增益
    ("64c_fs_s12",     "64c", "fs", dict(space="rgb", serpentine=True, clamp=True, strength=1.2), ()),
    ("64c_fs_s14",     "64c", "fs", dict(space="rgb", serpentine=True, clamp=True, strength=1.4), ()),
]


def prepare(src, pal, pre):
    """返回 (要抖动的图, 要用的调色板)。"""
    pal = pal
    for step in pre:
        if step == "gamut":
            src = D.gamut_map(src, pal)
        if step == "gamut_wb":
            src = D.gamut_map(src, pal, wb=True)
        if step == "gamut_wb2":
            src = D.gamut_map(src, pal, wb=True, mode="clip")
        if step.startswith("gamma"):
            src = D.gamma_L(src, float(step.split(":")[1]))
        if step == "l83":
            src = D.scale_L(src, 0.831)
        elif step.startswith("subset"):
            pal = D.subset_palette(pal, int(step[6:]))
    return src, pal


def run_one(algo, kw, src, pal):
    t0 = time.time()
    if algo == "nearest":
        idx = D.dither_nearest(src, pal, space=kw.get("space", "rgb"))
    elif algo == "fs":
        idx = D.dither_fs(src, pal, exact=len(pal) > 16, **kw)
    elif algo == "ordered":
        idx = D.dither_ordered(src, pal, **kw)
    elif algo == "pairmix":
        idx = D.dither_pairmix(src, pal, **kw)
    else:
        raise ValueError(algo)
    return idx, time.time() - t0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="images/DSCF1226.jpeg")
    ap.add_argument("--out", default="out/calib/cmp")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--no-render", action="store_true")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    src0 = D.load_fit(args.image, W, H, rotate=90, fit="cover")
    specs = sorted({v[1] for v in VARIANTS} | {"6c", "64c"})
    pals = {k: D.load_palette(k) for k in specs}

    # 覆盖度：源图每个像素到最近调色板色的距离（与算法无关，反映色域匹配）
    coverage = {}
    for k, (pal, _n) in pals.items():
        pw = D.rgb_to_lab(pal)
        s = D.rgb_to_lab(src0).reshape(-1, 3)
        d = np.empty(len(s), np.float32)
        for i in range(0, len(s), 65536):
            d[i:i + 65536] = np.sqrt(((s[i:i + 65536, None, :] - pw[None, :, :]) ** 2).sum(2)).min(1)
        coverage[k] = {
            "n": int(len(pal)),
            "mean": round(float(d.mean()), 1),
            "p50": round(float(np.median(d)), 1),
            "p90": round(float(np.percentile(d, 90)), 1),
            "frac_over12": round(float((d > 12).mean()), 3),
            "min_spacing": round(float(D._pal_spacing(pw).min()), 2),
            "med_spacing": round(float(np.median(D._pal_spacing(pw))), 2),
            "L_range": [round(float(pw[:, 0].min()), 1), round(float(pw[:, 0].max()), 1)],
            "C_max": round(float(np.hypot(pw[:, 1], pw[:, 2]).max()), 1),
        }
    # 源图自己的 L / 彩度范围，看看是否超出调色板
    sl = D.rgb_to_lab(src0)
    sc = np.hypot(sl[..., 1], sl[..., 2])
    coverage["source"] = {
        "L_p1_p99": [round(float(np.percentile(sl[..., 0], 1)), 1),
                     round(float(np.percentile(sl[..., 0], 99)), 1)],
        "C_p99": round(float(np.percentile(sc, 99)), 1),
    }
    print(json.dumps(coverage, ensure_ascii=False))

    hist_path = out / "metrics.json"
    metrics = json.load(open(hist_path)).get("variants", {}) if hist_path.exists() else {}

    todo = [v for v in VARIANTS if not args.only or v[0] in args.only]
    for name, pal_spec, algo, kw, pre in todo:
        pal0, _names = pals[pal_spec]
        src, pal = prepare(src0.copy(), pal0.copy(), pre)
        cache = out / f"{name}.idx.npy"
        if cache.exists():
            idx = np.load(cache)
            dt = 0.0
            print(f"[{name}] cached")
        else:
            idx, dt = run_one(algo, kw, src, pal)
            np.save(cache, idx)
            print(f"[{name}] {dt:.1f}s")
        rgb = D.render(idx, pal)
        if not args.no_render:
            from PIL import Image
            Image.fromarray(rgb).save(out / f"{name}.png")
        m = D.metrics(src, rgb, pal, idx)
        # 另算一组"对原始源图"的指标（色域映射组的目标被改了，两组数字不能混着看）
        if pre:
            m2 = D.metrics(src0, rgb, pal, idx)
            m["vs_orig_de76_mean"] = m2["de76_mean"]
            m["vs_orig_block8_de76_mean"] = m2["block8_de76_mean"]
            tgt = D.metrics(src0, src, pal)
            m["target_shift_block8"] = tgt["block8_de76_mean"]
        m.update({"palette": pal_spec, "algo": algo, "pre": list(pre),
                  "params": kw, "seconds": round(dt, 1)})
        metrics[name] = m
        print(f"  ΔE76 mean={m['de76_mean']:.2f} b8={m['block8_de76_mean']:.2f} "
              f"b32={m['block32_de76_mean']:.2f} flat3={m['flat3_frac']:.3f} "
              f"hf={m['hf_energy']:.2f} colors={m.get('colors_used')} "
              f"blk8col={m.get('block8_colors_mean', 0):.1f}")

    json.dump({"image": args.image, "coverage": coverage, "variants": metrics},
              open(hist_path, "w"), ensure_ascii=False, indent=1)
    print("wrote", hist_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
