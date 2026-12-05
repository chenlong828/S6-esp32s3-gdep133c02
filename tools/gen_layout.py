#!/usr/bin/env python3
"""生成校准图的版面描述 layout.json（与 firmware/lut_probe 的图像生成公式一致）。

固件按固定公式画图（白底 + 四角 ArUco + 6×8 或 8×8 格子），本工具产出与之一致的
格子坐标与标记位置，供 tools/panel_capture.py 取样。

用法：
    ./.venv/bin/python tools/gen_layout.py --rows 6 --cols 8 \
        --names "hold,W24,W48,SW24,SW48,SK24,SK48,K2S2" \
        -o firmware/lut_probe/main/chart/layout.json
"""
from __future__ import annotations

import argparse
import json

W, H = 1200, 1600
MARK, QUIET = 96, 16
MARGIN = 130
GUT = 5
PRIORS_6 = [0, 1, 2, 3, 5, 6]
PRIORS_8 = [0, 1, 2, 3, 4, 5, 6, 7]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=6)
    ap.add_argument("--cols", type=int, default=8)
    ap.add_argument("--names", default="", help="列名，逗号分隔")
    ap.add_argument("-o", "--out", required=True)
    args = ap.parse_args()

    pos = {0: (QUIET + 4, QUIET + 4),
           1: (W - QUIET - 4 - MARK, QUIET + 4),
           2: (W - QUIET - 4 - MARK, H - QUIET - 4 - MARK),
           3: (QUIET + 4, H - QUIET - 4 - MARK)}
    cx0, cy0, cx1, cy1 = MARGIN, MARGIN, W - MARGIN, H - MARGIN
    cw, ch = (cx1 - cx0) // args.cols, (cy1 - cy0) // args.rows
    priors = PRIORS_8 if args.rows == 8 else PRIORS_6

    cells = []
    for r in range(args.rows):
        for c in range(args.cols):
            x0, y0 = cx0 + c * cw, cy0 + r * ch
            cells.append({"index": r * args.cols + c, "r": r, "c": c,
                          "prior": priors[r] if r < len(priors) else r,
                          "edit": c, "third": False,
                          "rect": [x0 + GUT, y0 + GUT, x0 + cw - GUT, y0 + ch - GUT]})

    layout = {
        "w": W, "h": H, "cols": args.cols, "rows": args.rows,
        "content": [cx0, cy0, cx1, cy1],
        "markers": {str(k): [v[0], v[1], MARK] for k, v in pos.items()},
        "marker_centers": {str(k): [v[0] + MARK // 2, v[1] + MARK // 2] for k, v in pos.items()},
        "cells": cells,
        "edit_names": [s for s in args.names.split(",") if s],
    }
    json.dump(layout, open(args.out, "w"), indent=1)
    print(f"[ok] {args.out}: {args.cols}x{args.rows}  cw={cw} ch={ch}  cells={len(cells)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
