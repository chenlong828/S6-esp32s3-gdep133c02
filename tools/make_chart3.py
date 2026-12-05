#!/usr/bin/env python3
"""三遍对照图：同一张照片里直接比"两遍 vs 三遍"。

版面（6 行 × 8 列）
    row  = 第 1 遍先验色（黑/白/黄/红/蓝/绿）
    col 0..3 = 第 2 遍用 4 条"成对"编辑（K2S2 / K6S6 / S2K2 / S6K6），第 3 遍 **保持**
    col 4..7 = 同样的 4 条编辑，第 3 遍再补一条（K8S8）

判读：对同一行、同一组(col i, col i+4)，若 ΔE>5 → 第三遍是有效的新维度。

输出：pass1/pass2/pass3.bin、t2.bin/t3.bin（两遍的 800 B 波形表）、layout.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                ".cache-cad/ref/epaper-lut-research/tools"))
from epdlut import s6, lint  # noqa: E402

W, H = 1200, 1600
MARK, QUIET = 96, 16
MARK_POS = {0: (QUIET + 4, QUIET + 4),
            1: (W - QUIET - 4 - MARK, QUIET + 4),
            2: (W - QUIET - 4 - MARK, H - QUIET - 4 - MARK),
            3: (QUIET + 4, H - QUIET - 4 - MARK)}
CONTENT = (130, 130, W - 130, H - 130)
GUT = 5
PWR = "0F 00 28 2C 28 38"

PRIORS = [0, 1, 2, 3, 5, 6]
# 第 2 遍：四条"成对"编辑（上轮实测保留先验差异最好的几条）
P2 = {1: [("K", 2), ("S", 2)], 2: [("K", 6), ("S", 6)],
      5: [("S", 2), ("K", 2)], 6: [("S", 6), ("K", 6)]}
P2_ORDER = [1, 2, 5, 6]
P3_DOSE = [("K", 8), ("S", 8)]      # 第 3 遍补的一条


def build_table(spec: dict) -> bytes:
    t = s6.blank_table()
    for k, segs in spec.items():
        s6.set_block(t, k, s6.pack(segs) if segs else [])
    return s6.finalize(t)


def pack180(plane: np.ndarray) -> bytes:
    f = plane[::-1, ::-1]
    out = np.zeros((H, W // 2), np.uint8)
    out[:] = (f[:, 0::2] << 4) | (f[:, 1::2] & 0x0F)
    return out.tobytes()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    t2 = build_table({k: v for k, v in P2.items()})
    t3 = build_table({1: P3_DOSE})
    for name, tab in (("t2", t2), ("t3", t3)):
        r = lint.lint_s6(tab, panel="7.09", pwr=PWR, pll=0x08, cdi=0xF7, codes=[1, 2, 5, 6])
        print(f"[lint {name}] pass={r['pass']} fail={r['fail']}")
        if not r["pass"]:
            return 1

    p1 = np.ones((H, W), np.uint8)
    p2 = np.zeros((H, W), np.uint8)
    p3 = np.zeros((H, W), np.uint8)

    dic = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    for mid, (mx, my) in MARK_POS.items():
        g = cv2.aruco.generateImageMarker(dic, mid, 6)
        step = MARK // 6
        for iy in range(6):
            for ix in range(6):
                p1[my + iy * step:my + (iy + 1) * step, mx + ix * step:mx + (ix + 1) * step] = \
                    1 if g[iy, ix] >= 128 else 0

    x0, y0, x1, y1 = CONTENT
    cw = (x1 - x0) // 8
    ch = (y1 - y0) // 6
    cells = []
    for r in range(6):
        for c in range(8):
            cx0 = x0 + c * cw
            cy0 = y0 + r * ch
            code = P2_ORDER[c % 4]
            p1[cy0 + GUT:cy0 + ch - GUT, cx0 + GUT:cx0 + cw - GUT] = PRIORS[r]
            p2[cy0 + GUT:cy0 + ch - GUT, cx0 + GUT:cx0 + cw - GUT] = code
            if c >= 4:
                p3[cy0 + GUT:cy0 + ch - GUT, cx0 + GUT:cx0 + cw - GUT] = 1
            cells.append({"index": r * 8 + c, "r": r, "c": c,
                          "prior": PRIORS[r], "edit": code,
                          "third": (c >= 4),
                          "rect": [int(cx0 + GUT), int(cy0 + GUT),
                                   int(cx0 + cw - GUT), int(cy0 + ch - GUT)]})

    os.makedirs(args.out, exist_ok=True)
    for name, plane in (("pass1", p1), ("pass2", p2), ("pass3", p3)):
        open(os.path.join(args.out, f"{name}.bin"), "wb").write(pack180(plane))
    open(os.path.join(args.out, "t2.bin"), "wb").write(t2)
    open(os.path.join(args.out, "t3.bin"), "wb").write(t3)
    layout = {"kind": "test3", "w": W, "h": H, "cols": 8, "rows": 6, "content": CONTENT,
              "markers": {str(k): [v[0], v[1], MARK] for k, v in MARK_POS.items()},
              "marker_centers": {str(k): [v[0] + MARK // 2, v[1] + MARK // 2]
                                 for k, v in MARK_POS.items()},
              "cells": cells}
    json.dump(layout, open(os.path.join(args.out, "layout.json"), "w"), indent=1)
    print(f"[ok] {args.out}: pass1/2/3.bin t2.bin t3.bin layout.json")
    print(f"[设计] 左 4 列 = 两遍（保持）；右 4 列 = 两遍 + K8S8")
    print(f"[帧数] t2={s6.decode_table(t2).refresh_frames()}  t3={s6.decode_table(t3).refresh_frames()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
