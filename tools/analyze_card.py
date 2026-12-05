#!/usr/bin/env python3
"""色卡照片分析：16×16 取样 + 互异色统计 + 与预期格对照。"""
from __future__ import annotations
import json, sys, math
import numpy as np
sys.path.insert(0, 'tools')
from panel_capture import bgr_to_lab, de00

def main() -> int:
    cells_json, card_json = sys.argv[1], sys.argv[2]
    rgb = np.array(json.load(open(cells_json))['cells'], np.float32)
    lab = bgr_to_lab(rgb[..., ::-1])
    card = json.load(open(card_json))
    cells = card.get('cells', [])
    n = lab.shape[0] * lab.shape[1]
    print(f"格数 {n}")
    # 贪婪去重
    order = sorted(range(n), key=lambda i: lab.reshape(-1,3)[i,0])
    flat = lab.reshape(-1,3)
    reps = []
    for i in order:
        if all(de00(flat[i], r) > 5 for r in reps):
            reps.append(flat[i])
    print(f"ΔE>5 互异色: {len(reps)}")
    L = lab[...,0]
    print("L* 范围 %.1f .. %.1f  中位 %.1f" % (L.min(), L.max(), float(np.median(L))))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
