#!/usr/bin/env python3
"""生成"带基准标记的校准图"：两遍 DTM 载荷 + 版面描述。

设计要点
--------
1. 版面逻辑全在 Python（固件只负责把两个 960 000 B 的载荷当 DTM 发出去）；
2. 四角放 ArUco 标记（DICT_4X4_50, id 0..3），拍照后用它做透视归一化；
   标记 id 顺序本身就是方向标：如果 id0 出现在右下，说明画面被旋转了；
3. 出图时统一做 180° 校正（面板实际显示与缓冲坐标相反，见 native-color-roadmap.md §3.2）；
4. 输出 layout.json，供 tools/panel_capture.py 直接按已知坐标取样。

用法：
    ./.venv/bin/python tools/make_chart.py --kind matrix --out firmware/lut_probe/main/chart
    ./.venv/bin/python tools/make_chart.py --kind palette --entries "0,0;0,7;..." --out ...
"""
from __future__ import annotations

import argparse
import json
import os

import cv2
import numpy as np

W, H = 1200, 1600
MARK = 96                     # 标记边长（6 模块 × 16 px）
QUIET = 16                    # 静区（≥1 模块），必须是白
MARK_POS = {                  # id -> 左上角（模型坐标，左上原点）
    0: (QUIET + 4, QUIET + 4),
    1: (W - QUIET - 4 - MARK, QUIET + 4),
    2: (W - QUIET - 4 - MARK, H - QUIET - 4 - MARK),
    3: (QUIET + 4, H - QUIET - 4 - MARK),
}
MARGIN = 130                  # 内容区边距（要留出标记 + 静区）
CONTENT = (MARGIN, MARGIN, W - MARGIN, H - MARGIN)   # x0,y0,x1,y1

# 第 2 遍编辑码 -> 轨迹（与 firmware 里 t_edit.bin 一致）
EDIT_NAMES = ["hold", "K2S2", "K6S6", "K16S16", "S16K16", "S2K2", "S6K6", "K32S32"]


def aruco_patterns() -> dict[int, np.ndarray]:
    dic = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    out = {}
    for mid in MARK_POS:
        img = cv2.aruco.generateImageMarker(dic, mid, 6)   # 4 模块 + 1 圈白边
        out[mid] = (img > 127).astype(np.uint8)            # 1 = 白
    return out


def build(kind: str, priors_grid, edits_grid, cols, rows):
    """返回模型坐标下的两个码平面（uint8, H×W）。"""
    p1 = np.full((H, W), 1, np.uint8)     # 白底（标记需要白色静区）
    p2 = np.full((H, W), 0, np.uint8)     # 默认 hold

    # 标记画在白底上（静区天然满足）
    pats = aruco_patterns()
    for mid, (mx, my) in MARK_POS.items():
        pat = pats[mid]
        step = MARK // pat.shape[0]
        for iy in range(pat.shape[0]):
            for ix in range(pat.shape[1]):
                y0 = my + iy * step
                x0 = mx + ix * step
                p1[y0:y0 + step, x0:x0 + step] = 1 if pat[iy][ix] else 0

    # 内容区格子
    x0, y0, x1, y1 = CONTENT
    cw = (x1 - x0) // cols
    ch = (y1 - y0) // rows
    gut = 4
    cells = []
    for r in range(rows):
        for c in range(cols):
            cx0 = x0 + c * cw
            cy0 = y0 + r * ch
            prior = priors_grid[r][c]
            edit = edits_grid[r][c]
            p1[cy0 + gut:cy0 + ch - gut, cx0 + gut:cx0 + cw - gut] = prior
            p2[cy0 + gut:cy0 + ch - gut, cx0 + gut:cx0 + cw - gut] = edit
            cells.append({"index": r * cols + c, "r": r, "c": c,
                          "prior": int(prior), "edit": int(edit),
                          "rect": [int(cx0 + gut), int(cy0 + gut),
                                   int(cx0 + cw - gut), int(cy0 + ch - gut)]})
    return p1, p2, cells


def pack_180(plane: np.ndarray) -> bytes:
    """模型平面 -> DTM 载荷（4bpp，高 nibble 在左；同时做 180° 校正）。"""
    flipped = plane[::-1, ::-1]
    assert flipped.shape == (H, W)
    out = np.zeros((H, W // 2), np.uint8)
    out[:, :] = (flipped[:, 0::2] << 4) | (flipped[:, 1::2] & 0x0F)
    return out.tobytes()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=["matrix", "palette"], required=True)
    ap.add_argument("--cols", type=int, default=None)
    ap.add_argument("--rows", type=int, default=None)
    ap.add_argument("--entries", default=None, help='调色板 "prior,edit;prior,edit;..."')
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    if args.kind == "matrix":
        cols, rows = 8, 6
        priors = [[0, 1, 2, 3, 5, 6][r] for r in range(rows)]
        pr_grid = [[p] * cols for p in priors]
        ed_grid = [[c for c in range(cols)] for _ in range(rows)]
    else:
        entries = [tuple(int(v) for v in e.split(",")) for e in args.entries.split(";")]
        cols = args.cols or 6
        rows = args.rows or ((len(entries) + cols - 1) // cols)
        assert cols * rows == len(entries), f"{cols}x{rows} != {len(entries)}"
        pr_grid = [[entries[r * cols + c][0] for c in range(cols)] for r in range(rows)]
        ed_grid = [[entries[r * cols + c][1] for c in range(cols)] for r in range(rows)]

    p1, p2, cells = build(args.kind, pr_grid, ed_grid, cols, rows)
    os.makedirs(args.out, exist_ok=True)
    open(os.path.join(args.out, "pass1.bin"), "wb").write(pack_180(p1))
    open(os.path.join(args.out, "pass2.bin"), "wb").write(pack_180(p2))

    layout = {
        "kind": args.kind, "w": W, "h": H, "cols": cols, "rows": rows,
        "content": CONTENT,
        "markers": {str(k): [int(v[0]), int(v[1]), MARK] for k, v in MARK_POS.items()},
        "marker_centers": {str(k): [int(v[0]) + MARK // 2, int(v[1]) + MARK // 2]
                           for k, v in MARK_POS.items()},
        "cells": cells,
        "edit_names": EDIT_NAMES,
    }
    json.dump(layout, open(os.path.join(args.out, "layout.json"), "w"), indent=1)
    print(f"[ok] {args.out}: pass1.bin pass2.bin layout.json  ({cols}x{rows})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
