#!/usr/bin/env python3
"""从实测的 (先验×编辑) 矩阵生成校准表与调色板。

输入：tools/panel_capture.py 产出的 cells.json（rows=先验，cols=编辑码）
输出：
    out/calib/calib48.json    48 个组合的实测色（这就是"校准表"）
    out/calib/paletteN.json   选出的 N 色原生调色板（含 prior/edit 与实测 RGB/Lab）
    --print-entries           直接打印 make_chart.py 需要的 --entries 字符串

用法：
    ./.venv/bin/python tools/calibrate.py out/probe/m4/cells.json -n 24
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from panel_capture import de00  # noqa: E402

PRIOR = [0, 1, 2, 3, 5, 6]
EDIT_NAMES = ["hold", "K2S2", "K6S6", "K16S16", "S16K16", "S2K2", "S6K6", "K32S32"]


def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    u8 = np.clip(rgb, 0, 255).astype(np.uint8).reshape(-1, 1, 3)
    lab = cv2.cvtColor(u8, cv2.COLOR_RGB2LAB).astype(np.float64).reshape(-1, 3)
    lab[:, 0] *= 100.0 / 255.0
    lab[:, 1] -= 128.0
    lab[:, 2] -= 128.0
    return lab


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cells_json")
    ap.add_argument("-n", "--num", type=int, default=24)
    ap.add_argument("--min-de", type=float, default=5.0, help="只统计高于此值的状态数")
    ap.add_argument("--out", default="out/calib")
    ap.add_argument("--print-entries", action="store_true")
    args = ap.parse_args()

    d = json.load(open(args.cells_json))
    rgb = np.array(d["cells"], np.float64)            # rows x cols x 3
    rows, cols = rgb.shape[:2]
    lab = rgb_to_lab(rgb.reshape(-1, 3)).reshape(rows, cols, 3)

    entries = []
    for r in range(rows):
        for c in range(cols):
            entries.append({
                "prior": PRIOR[r], "edit": c, "edit_name": EDIT_NAMES[c],
                "rgb": [int(v) for v in rgb[r][c]],
                "lab": [round(float(v), 2) for v in lab[r][c]],
            })

    # 可分辨状态数（贪心去重）
    def distinct(thr):
        reps = []
        for e in entries:
            v = np.array(e["lab"])
            if all(de00(v, x) > thr for x in reps):
                reps.append(v)
        return len(reps)

    os.makedirs(args.out, exist_ok=True)
    json.dump({"source": args.cells_json, "priors": PRIOR, "edits": EDIT_NAMES,
               "entries": entries}, open(os.path.join(args.out, "calib48.json"), "w"), indent=1)

    # 贪心最远点选色
    labs = [np.array(e["lab"]) for e in entries]
    best = max(((de00(labs[i], labs[j]), i, j) for i in range(len(entries))
                for j in range(i + 1, len(entries))))
    sel = [best[1], best[2]]
    while len(sel) < args.num:
        sel.append(max((min(de00(labs[k], labs[s]) for s in sel), k)
                       for k in range(len(entries)) if k not in sel)[1])
    mind = min(de00(labs[a], labs[b]) for a in sel for b in sel if a < b)

    palette = [entries[k] for k in sel]
    json.dump({"n": args.num, "min_pair_de00": round(mind, 2), "entries": palette},
              open(os.path.join(args.out, f"palette{args.num}.json"), "w"), indent=1)

    print(f"[校准表] {args.cells_json}  {rows}x{cols} = {len(entries)} 个组合")
    print(f"[状态数] ΔE>{args.min_de}: {distinct(args.min_de)}；ΔE>3: {distinct(3.0)}")
    print(f"[调色板] {args.num} 色，最小相邻 ΔE00 = {mind:.1f}")
    print("  idx  prior  edit    RGB")
    for i, e in enumerate(palette):
        print(f"  {i:3d}    {e['prior']:2d}  {e['edit_name']:>6s}  {e['rgb']}")

    if args.print_entries:
        print("\n--entries \"" + ";".join(f"{e['prior']},{e['edit']}" for e in palette) + "\"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
