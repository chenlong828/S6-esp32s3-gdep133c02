#!/usr/bin/env python3
"""分析 6×8 跃迁矩阵的实拍照片：检测网格 → 取每格中位色 → 算 ΔE00 → 聚类数状态数。

用法：
    ./.venv/bin/python tools/analyze_matrix.py images/matrix.jpg
    ./.venv/bin/python tools/analyze_matrix.py images/matrix.jpg --rows 6 --cols 8
"""
from __future__ import annotations

import argparse
import itertools
import json

import numpy as np
from PIL import Image


# ---------------------------------------------------------------- 颜色
def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """rgb: (...,3) 0-255 -> CIE Lab (D65)."""
    c = rgb.astype(np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124, 0.3576, 0.1805],
                  [0.2126, 0.7152, 0.0722],
                  [0.0193, 0.1192, 0.9505]])
    xyz = c @ m.T
    xyz = xyz / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16.0 / 116.0)
    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1)


def de00(lab1: np.ndarray, lab2: np.ndarray) -> float:
    """CIEDE2000。"""
    L1, a1, b1 = lab1
    L2, a2, b2 = lab2
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    Cb = (C1 + C2) / 2
    G = 0.5 * (1 - np.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7))) if Cb > 0 else 0.0
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360
    dLp = L2 - L1
    dCp = C2p - C1p
    if C1p * C2p == 0:
        dhp = 0.0
    else:
        dhp = h2p - h1p
        if dhp > 180:
            dhp -= 360
        elif dhp < -180:
            dhp += 360
    dHp = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dhp / 2))
    Lbp = (L1 + L2) / 2
    Cbp = (C1p + C2p) / 2
    if C1p * C2p == 0:
        hbp = h1p + h2p
    else:
        if abs(h1p - h2p) <= 180:
            hbp = (h1p + h2p) / 2
        elif h1p + h2p < 360:
            hbp = (h1p + h2p + 360) / 2
        else:
            hbp = (h1p + h2p - 360) / 2
    T = (1 - 0.17 * np.cos(np.radians(hbp - 30)) + 0.24 * np.cos(np.radians(2 * hbp))
         + 0.32 * np.cos(np.radians(3 * hbp + 6)) - 0.20 * np.cos(np.radians(4 * hbp - 63)))
    dtheta = 30 * np.exp(-((hbp - 275) / 25) ** 2)
    Rc = 2 * np.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7)) if Cbp > 0 else 0.0
    Sl = 1 + (0.015 * (Lbp - 50) ** 2) / np.sqrt(20 + (Lbp - 50) ** 2)
    Sc = 1 + 0.045 * Cbp
    Sh = 1 + 0.015 * Cbp * T
    Rt = -np.sin(np.radians(2 * dtheta)) * Rc
    return float(np.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2
                         + Rt * (dCp / Sc) * (dHp / Sh)))


# ---------------------------------------------------------------- 网格检测
def find_lines(profile: np.ndarray, n_expected: int) -> list[int]:
    """在 1D 暗度剖面里找 n_expected 条暗线（返回像素位置）。"""
    thresh = max(0.55, float(profile.max()) * 0.75)
    cand = np.where(profile >= thresh)[0]
    if len(cand) == 0:
        return []
    groups, cur = [], [cand[0]]
    for x in cand[1:]:
        if x - cur[-1] <= 3:
            cur.append(x)
        else:
            groups.append(cur)
            cur = [x]
    groups.append(cur)
    centers = [int(np.mean(g)) for g in groups]
    # 若线太多，取暗度最强的 n_expected 条
    if len(centers) > n_expected:
        strength = [float(profile[c]) for c in centers]
        keep = sorted(np.argsort(strength)[-n_expected:])
        centers = [centers[i] for i in keep]
    return centers


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--rows", type=int, default=6)
    ap.add_argument("--cols", type=int, default=8)
    ap.add_argument("--save-json", default=None)
    args = ap.parse_args()

    im = Image.open(args.image).convert("RGB")
    arr = np.asarray(im).astype(np.float64)
    H, W = arr.shape[:2]
    lum = 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]
    lum /= 255.0
    dark = (lum < 0.22).astype(np.float64)

    y0, y1 = int(H * 0.35), int(H * 0.65)
    x0, x1 = int(W * 0.35), int(W * 0.65)

    vp = dark[y0:y1, :].mean(axis=0)          # 竖线：在中间一条横带里是否全暗
    hp = dark[:, x0:x1].mean(axis=1)          # 横线：在中间一条竖带里是否全暗

    vlines = find_lines(vp, args.cols + 1)
    hlines = find_lines(hp, args.rows + 1)
    print(f"[grid] 图像 {W}x{H}")
    print(f"[grid] 竖线 {len(vlines)} 条: {vlines}")
    print(f"[grid] 横线 {len(hlines)} 条: {hlines}")
    if len(vlines) != args.cols + 1 or len(hlines) != args.rows + 1:
        print("[grid] !! 线数不符，改用等分回退")
        if len(vlines) < 2:
            vlines = [int(W * 0.07), int(W * 0.96)]
        if len(hlines) < 2:
            hlines = [int(H * 0.09), int(H * 0.94)]
        vlines = [vlines[0] + i * (vlines[-1] - vlines[0]) / args.cols for i in range(args.cols + 1)]
        hlines = [hlines[0] + i * (hlines[-1] - hlines[0]) / args.rows for i in range(args.rows + 1)]

    cells = []
    for r in range(args.rows):
        row = []
        ya, yb = hlines[r], hlines[r + 1]
        for c in range(args.cols):
            xa, xb = vlines[c], vlines[c + 1]
            # 取格子中央 50% 区域的中位色
            mx = (xb - xa) * 0.25
            my = (yb - ya) * 0.25
            patch = arr[int(ya + my):int(yb - my), int(xa + mx):int(xb - mx)]
            if patch.size == 0:
                row.append(((0, 0, 0), (0, 0, 0)))
                continue
            med = np.median(patch.reshape(-1, 3), axis=0)
            spread = patch.reshape(-1, 3).std(axis=0).max()
            row.append((med, spread))
        cells.append(row)

    labs = [[srgb_to_lab(np.array(rgb)) for rgb, _ in r] for r in cells]

    print("\n[cell] 每格中位 RGB / 亮度 L*")
    for r in range(args.rows):
        line = []
        for c in range(args.cols):
            rgb = cells[r][c][0]
            line.append(f"{int(rgb[0]):3d},{int(rgb[1]):3d},{int(rgb[2]):3d}")
        print(f"  r{r}: " + " | ".join(line))

    print("\n[a] 每一列在 6 行之间的最大色差（越大说明这一列越可能是“保持/无编辑”列）")
    for c in range(args.cols):
        mx = max(de00(labs[r][c], labs[r2][c])
                 for r, r2 in itertools.combinations(range(args.rows), 2))
        print(f"  col{c}: max ΔE00 across rows = {mx:6.2f}")

    print("\n[b] 每一行内部相邻列的 ΔE00")
    for r in range(args.rows):
        ds = [de00(labs[r][c], labs[r][c + 1]) for c in range(args.cols - 1)]
        print(f"  r{r}: " + " ".join(f"{d:5.1f}" for d in ds))

    all_lab = [labs[r][c] for r in range(args.rows) for c in range(args.cols)]
    print("\n[c] 48 格聚类（阈值 3 / 5 dE00）")
    for thr in (3.0, 5.0):
        reps = []
        for lb in all_lab:
            if all(de00(lb, r) > thr for r in reps):
                reps.append(lb)
        print(f"  ΔE>{thr}: {len(reps)} 个可分辨状态")

    if args.save_json:
        data = {
            "grid": {"vlines": [int(v) for v in vlines], "hlines": [int(v) for v in hlines]},
            "cells": [[[float(x) for x in cells[r][c][0]] for c in range(args.cols)]
                      for r in range(args.rows)],
        }
        json.dump(data, open(args.save_json, "w"), indent=1)
        print(f"\n[save] {args.save_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
