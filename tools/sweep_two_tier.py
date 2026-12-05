#!/usr/bin/env python3
"""分层抖动参数扫描：基础 6 色 + 中间色，λ 控制"中间色的使用门槛"。

    λ = 0      → 等价于"64 色就近量化"（中间色随便用）
    λ = ∞      → 等价于"只用 6 色"
    中间值     → 只在"6 色对冲幅度大"的地方掺中间色

用法：
    ./.venv/bin/python tools/sweep_two_tier.py --image images/DSCF1226.jpeg
    ./.venv/bin/python tools/sweep_two_tier.py --image images/DSCF7989.jpg --lams 4 9 16
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dither as D  # noqa: E402


def split_palettes(base: str = "6cp", full: str = "64c", min_sep: float = 6.0):
    P6, _ = D.load_palette(base)
    P64, _ = D.load_palette(full)
    lab6 = D.rgb_to_lab(P6)
    lab64 = D.rgb_to_lab(P64)
    keep = [i for i, l in enumerate(lab64)
            if np.sqrt(((lab6 - l) ** 2).sum(1)).min() > min_sep]
    return P6, P64[keep]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="images/DSCF1226.jpeg")
    ap.add_argument("--lams", nargs="*", type=float, default=[0.0, 4.0, 9.0, 16.0, 25.0, 49.0, 1e9])
    ap.add_argument("--out", default="out/calib/tier")
    ap.add_argument("--gamut", action="store_true", help="先做色域映射（黑点锚定+白点）")
    ap.add_argument("--strength", type=float, default=1.0)
    ap.add_argument("--thetas", nargs="*", type=float, default=None, help="门槛式扫描（ΔE）")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    src0 = D.load_fit(args.image, 1200, 1600, rotate=90, fit="cover")
    P6, Pm = split_palettes()
    pal_all = np.vstack([P6, Pm])
    src = D.gamut_map(src0, pal_all, wb=True, mode="clip") if args.gamut else src0

    rows = []
    combos = ([("theta", t, None) for t in args.thetas] if args.thetas
              else [("lam", None, l) for l in args.lams])
    for mode, theta, lam in combos:
        t0 = time.time()
        st = {}
        idx = D.dither_two_tier(src, P6, Pm, lam=(lam if lam is not None else 1e9),
                                theta=theta, serpentine=True, clamp=True,
                                strength=args.strength, stats=st)
        rgb = D.render(idx, pal_all)
        m = D.metrics(src, rgb, pal_all, idx)
        m2 = D.metrics(src0, rgb, pal_all)
        rows.append({"lam": lam, "theta": theta, "b8": m["block8_de76_mean"], "b32": m["block32_de76_mean"],
                     "px": m["de76_mean"], "hf": m["hf_energy"], "flat3": m["flat3_frac"],
                     "colors": m["colors_used"], "base": st["base_share"],
                     "inter": st["inter_share"], "n_inter": st["n_inter_used"],
                     "vs_orig_b8": m2["block8_de76_mean"],
                     "sec": round(time.time() - t0, 1)})
        name = (f"theta{theta:g}" if theta is not None else f"lam{lam:g}") + ("_g" if args.gamut else "")
        from PIL import Image
        Image.fromarray(rgb).save(out / f"{name}.png")
        tagtxt = f"θ={theta:5.1f}" if theta is not None else f"λ={lam:8.1f}"
        print(f"{tagtxt} 8×8={m['block8_de76_mean']:5.2f} 32×32={m['block32_de76_mean']:5.2f} "
              f"像素={m['de76_mean']:5.1f} 颗粒hf={m['hf_energy']:5.2f} flat3={m['flat3_frac']:.3f} "
              f"基础色{st['base_share']*100:4.0f}% 中间色{st['inter_share']*100:4.0f}% "
              f"({st['n_inter_used']}个) {time.time()-t0:.0f}s")
    tag = "theta" if args.thetas else "lam"
    json.dump(rows, open(out / f"sweep_{tag}{'_g' if args.gamut else ''}.json", "w"), indent=1)
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
