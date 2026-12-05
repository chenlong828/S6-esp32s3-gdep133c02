#!/usr/bin/env python3
"""用实测的原生调色板渲染照片（无抖动），并附一条调色板色卡供复测。

输入：照片 + tools/calibrate.py 产出的 paletteN.json
输出：pass1.bin / pass2.bin（各 960 000 B，含 180° 校正）+ layout.json（色卡格子坐标）

版面：
    四角 ArUco 标记（id 0=左上 1=右上 2=右下 3=左下）
    上部：照片区（量化到调色板，每像素取最近色对应的 (prior, edit)）
    下部：调色板色卡（12 × 2，用于拍照复测）

用法：
    ./.venv/bin/python tools/render_native.py images/genshin01_1200x1600.jpg \
        --palette out/calib/palette24.json --out firmware/lut_probe/main/chart
"""
from __future__ import annotations

import argparse
import json
import os

import cv2
import numpy as np
from PIL import Image

W, H = 1200, 1600
MARK, QUIET = 96, 16
MARK_POS = {0: (QUIET + 4, QUIET + 4),
            1: (W - QUIET - 4 - MARK, QUIET + 4),
            2: (W - QUIET - 4 - MARK, H - QUIET - 4 - MARK),
            3: (QUIET + 4, H - QUIET - 4 - MARK)}
CONTENT = (130, 130, W - 130, H - 130)
PHOTO_H = 1100                      # 照片区高度
GUT = 5


def aruco():
    dic = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    return {i: cv2.aruco.generateImageMarker(dic, i, 6) for i in MARK_POS}


def rgb2lab(rgb: np.ndarray) -> np.ndarray:
    u8 = np.clip(rgb, 0, 255).astype(np.uint8).reshape(-1, 1, 3)
    lab = cv2.cvtColor(u8, cv2.COLOR_RGB2LAB).astype(np.float64).reshape(-1, 3)
    lab[:, 0] *= 100 / 255
    lab[:, 1] -= 128
    lab[:, 2] -= 128
    return lab


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("photo")
    ap.add_argument("--palette", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--preview", default=None)
    args = ap.parse_args()

    pal = json.load(open(args.palette))
    entries = pal["entries"]
    pal_rgb = np.array([e["rgb"] for e in entries], np.float64)
    pal_lab = rgb2lab(pal_rgb)

    p1 = np.full((H, W), 1, np.uint8)          # 白底
    p2 = np.full((H, W), 0, np.uint8)          # 默认保持

    pats = aruco()
    for mid, (mx, my) in MARK_POS.items():
        g = pats[mid]
        step = MARK // g.shape[0]
        for iy in range(g.shape[0]):
            for ix in range(g.shape[1]):
                p1[my + iy * step:my + (iy + 1) * step, mx + ix * step:mx + (ix + 1) * step] = \
                    1 if g[iy, ix] >= 128 else 0

    x0, y0, x1, y1 = CONTENT
    pw, ph = x1 - x0, PHOTO_H

    # ---- 照片区 ----
    img = np.asarray(Image.open(args.photo).convert("RGB"))
    ih, iw = img.shape[:2]
    scale = max(pw / iw, ph / ih)
    nw, nh = int(round(iw * scale)), int(round(ih * scale))
    img = np.asarray(Image.fromarray(img).resize((nw, nh), Image.LANCZOS))
    ox, oy = (nw - pw) // 2, (nh - ph) // 2
    img = img[oy:oy + ph, ox:ox + pw]

    plab = rgb2lab(img.reshape(-1, 3))
    d = ((plab[:, None, :] - pal_lab[None, :, :]) ** 2).sum(axis=2)
    idx = d.argmin(axis=1).reshape(ph, pw)

    prior_map = np.array([e["prior"] for e in entries], np.uint8)[idx]
    edit_map = np.array([e["edit"] for e in entries], np.uint8)[idx]
    p1[y0:y0 + ph, x0:x0 + pw] = prior_map
    p2[y0:y0 + ph, x0:x0 + pw] = edit_map

    # ---- 调色板色卡 ----
    cols, rows = 12, 2
    gy0 = y0 + ph + 10
    cw = pw // cols
    chh = (y1 - gy0) // rows
    cells = []
    for r in range(rows):
        for c in range(cols):
            i = r * cols + c
            if i >= len(entries):
                break
            e = entries[i]
            cx0 = x0 + c * cw
            cy0 = gy0 + r * chh
            p1[cy0 + GUT:cy0 + chh - GUT, cx0 + GUT:cx0 + cw - GUT] = e["prior"]
            p2[cy0 + GUT:cy0 + chh - GUT, cx0 + GUT:cx0 + cw - GUT] = e["edit"]
            cells.append({"index": i, "r": r, "c": c, "prior": e["prior"], "edit": e["edit"],
                          "rect": [int(cx0 + GUT), int(cy0 + GUT),
                                   int(cx0 + cw - GUT), int(cy0 + chh - GUT)]})

    # ---- 打包（180° 校正）----
    def pack(plane):
        f = plane[::-1, ::-1]
        out = np.zeros((H, W // 2), np.uint8)
        out[:] = (f[:, 0::2] << 4) | (f[:, 1::2] & 0x0F)
        return out.tobytes()

    os.makedirs(args.out, exist_ok=True)
    open(os.path.join(args.out, "pass1.bin"), "wb").write(pack(p1))
    open(os.path.join(args.out, "pass2.bin"), "wb").write(pack(p2))
    layout = {"kind": "native_photo", "w": W, "h": H, "cols": cols, "rows": rows,
              "content": CONTENT, "photo_rect": [x0, y0, x0 + pw, y0 + ph],
              "markers": {str(k): [v[0], v[1], MARK] for k, v in MARK_POS.items()},
              "marker_centers": {str(k): [v[0] + MARK // 2, v[1] + MARK // 2]
                                 for k, v in MARK_POS.items()},
              "cells": cells, "palette": args.palette,
              "edit_names": ["hold", "K2S2", "K6S6", "K16S16", "S16K16", "S2K2", "S6K6", "K32S32"]}
    json.dump(layout, open(os.path.join(args.out, "layout.json"), "w"), indent=1)

    if args.preview:
        prev = np.zeros((H, W, 3), np.uint8)
        prev[:] = 255
        prev[y0:y0 + ph, x0:x0 + pw] = pal_rgb.astype(np.uint8)[idx]
        for cell in cells:
            cx0, cy0, cx1, cy1 = cell["rect"]
            prev[cy0:cy1, cx0:cx1] = pal_rgb[cell["index"]].astype(np.uint8)
        Image.fromarray(prev).resize((W // 2, H // 2), Image.LANCZOS).save(args.preview)
        print(f"[preview] {args.preview}")

    print(f"[ok] {args.out}: pass1.bin pass2.bin layout.json  palette={len(entries)} 色")
    print(f"[量化] 每色占比: ", end="")
    cnt = np.bincount(idx.ravel(), minlength=len(entries))
    order = np.argsort(-cnt)
    print(", ".join(f"#{i}:{100*cnt[i]/idx.size:.1f}%" for i in order[:8]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
