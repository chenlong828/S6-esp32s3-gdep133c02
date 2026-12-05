#!/usr/bin/env python3
"""把色卡规格（cards/*.json，8×8 或 16×16）编译成固件用的 C 数据。

色卡规格：
{
  "name": "B1",
  "cols": 16, "rows": 16,
  "segments": [{"table": "redw2", "pll": 2}, ...],
  "cells": [{"r":0,"c":0,"prior":3,"seg":0,"code":1}, ...]
}

- segments 的 table 可以是 tools/make_edit_table.py 的 preset 名，
  也可以是 {"segs": {"1": [["SK",2],["W",2]], ...}} 的显式定义（键为码 0-7）。
- 每格 prior 0-7、seg 段号、code 0-7；没写的格子默认 prior=1、seg=0、code=0（保持）。

用法：
  ./.venv/bin/python tools/gen_card.py cards/P64C.json
输出：
  firmware/lut_probe/main/card_data.c / card_data.h
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                ".cache-cad/ref/epaper-lut-research/tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from epdlut import s6, lint  # noqa: E402
import make_edit_table as met  # noqa: E402

PWR = met.PWR
CDI = met.CDI


def _build_simple(t, segs_map):
    for k in range(8):
        segs = segs_map.get(str(k), segs_map.get(k, []))
        rows = s6.pack([(lv, int(n)) for lv, n in segs]) if segs else []
        s6.set_block(t, k, rows)


def _build_long2(t, spec):
    for k, sp in spec.items():
        if sp[0] == "plain":
            s6.set_block(t, k, s6.pack(sp[1]) if sp[1] else [])
            continue
        _, pre, m, group, tail = sp
        rows = s6.pack(pre) if pre else []
        ph = [s6.Phase(lv, n) for lv, n in group] + [s6.Phase("", 0)] * (6 - len(group))
        rows = rows + [s6.Row(m, 1, 0, ph)]
        if tail:
            rows = rows + s6.pack(tail)
        s6.set_block(t, k, rows)


def _build_freq(t, spec):
    shape = {1: (1, 1), 2: (1, 1), 3: (2, 2), 4: (2, 2), 5: (4, 4), 6: (4, 4), 7: (8, 8)}
    for k, m in spec.items():
        if not m:
            s6.set_block(t, k, [])
            continue
        n, _ = shape[k]
        ends_k = k % 2 == 1
        a = s6.Phase("S" if ends_k else "K", n)
        b = s6.Phase("K" if ends_k else "S", n)
        rows = [s6.Row(m, 1, 0, [a, b, s6.Phase("", 0), s6.Phase("", 0),
                                  s6.Phase("", 0), s6.Phase("", 0)])]
        s6.set_block(t, k, rows)


def build_table(spec) -> bytes:
    t = s6.blank_table()
    name = None
    if isinstance(spec, str):
        name = spec
        if spec not in met.PRESETS:
            raise SystemExit(f"未知 preset: {spec}")
        spec = met.PRESETS[spec]
    if name == "long2":
        _build_long2(t, spec)
    elif name == "freq":
        _build_freq(t, spec)
    else:
        _build_simple(t, spec.get("segs", spec) if isinstance(spec, dict) else spec)
    e = s6.finalize(t)
    r = lint.lint_s6(e, panel="7.09", pwr=PWR, pll=0x08, cdi=CDI,
                     codes=[1, 2, 3, 4, 5, 6, 7])
    if not r["pass"]:
        raise SystemExit(f"电荷闸门未过: {r['fail']}")
    return e


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("card")
    ap.add_argument("-o", "--out", default="firmware/lut_probe/main")
    args = ap.parse_args()

    card = json.load(open(args.card))
    cols, rows = int(card["cols"]), int(card["rows"])
    n = cols * rows
    segs = card["segments"]
    cells = card.get("cells", [])
    if not (cols == rows == 16):
        print(f"[warn] 非 16x16: {cols}x{rows}")

    prior = [1] * n
    planes = [[0] * n for _ in segs]
    pal_prior = [1] * n
    pal_seg = [0] * n
    pal_code = [0] * n
    for c in cells:
        i = int(c["r"]) * cols + int(c["c"])
        prior[i] = int(c["prior"]) & 7
        drives = []
        if "seg" in c:
            drives.append((int(c["seg"]), int(c["code"])))
        if "seg3" in c:
            drives.append((int(c["seg3"]), int(c.get("code3", 0))))
        for d in c.get("drives", []):
            drives.append((int(d["seg"]), int(d["code"])))
        pal_prior[i] = prior[i]
        if drives:
            pal_seg[i] = drives[0][0]
            pal_code[i] = drives[0][1] & 7
        for sg, cd in drives:
            if not (0 <= sg < len(segs)):
                raise SystemExit(f"格 {i} 段号 {sg} 越界")
            planes[sg][i] = cd & 7

    tables = [build_table(s["segs"] if "segs" in s else s["table"]) for s in segs]
    plls = [int(s.get("pll", 2)) & 7 for s in segs]

    total_frames = 0
    for e in tables:
        total_frames += s6.decode_table(e).refresh_frames()

    h = ["#pragma once", "#include <stdint.h>",
         f'#define CARD_NAME "{card.get("name", "card")}"',
         f"#define CARD_COLS {cols}", f"#define CARD_ROWS {rows}",
         f"#define CARD_SEG_COUNT {len(segs)}",
         "extern const int card_seg_count;",
         "extern const int card_cols;",
         "extern const int card_rows;",
         "extern const uint8_t card_tables[CARD_SEG_COUNT][800];",
         "extern const uint8_t card_pll[CARD_SEG_COUNT];",
         "extern const uint8_t card_prior[CARD_ROWS*CARD_COLS];",
         "extern const uint8_t card_planes[CARD_SEG_COUNT][CARD_ROWS*CARD_COLS];",
         "extern const uint8_t card_pal_prior[CARD_ROWS*CARD_COLS];",
         "extern const uint8_t card_pal_seg[CARD_ROWS*CARD_COLS];",
         "extern const uint8_t card_pal_code[CARD_ROWS*CARD_COLS];", ""]
    c = ['#include "card_data.h"', "",
         f"const int card_seg_count = CARD_SEG_COUNT;",
         f"const int card_cols = CARD_COLS;", f"const int card_rows = CARD_ROWS;",
         "const uint8_t card_tables[CARD_SEG_COUNT][800] = {"]
    for e in tables:
        c.append("  {" + ",".join(f"0x{b:02x}" for b in e) + "},")
    c.append("};")
    c.append("const uint8_t card_pll[CARD_SEG_COUNT] = {" + ",".join(map(str, plls)) + "};")
    c.append("const uint8_t card_pal_prior[CARD_ROWS*CARD_COLS] = {" + ",".join(map(str, pal_prior)) + "};")
    c.append("const uint8_t card_pal_seg[CARD_ROWS*CARD_COLS] = {" + ",".join(map(str, pal_seg)) + "};")
    c.append("const uint8_t card_pal_code[CARD_ROWS*CARD_COLS] = {" + ",".join(map(str, pal_code)) + "};")
    c.append("const uint8_t card_prior[CARD_ROWS*CARD_COLS] = {" + ",".join(map(str, prior)) + "};")
    c.append("const uint8_t card_planes[CARD_SEG_COUNT][CARD_ROWS*CARD_COLS] = {")
    for pl in planes:
        c.append("  {" + ",".join(map(str, pl)) + "},")
    c.append("};")
    c.append("")

    os.makedirs(args.out, exist_ok=True)
    open(os.path.join(args.out, "card_data.h"), "w").write("\n".join(h))
    open(os.path.join(args.out, "card_data.c"), "w").write("\n".join(c))
    print(f"[ok] {card.get('name')}: {len(segs)} 段, 表总帧 {total_frames}, "
          f"约 {total_frames * 0.0197:.1f}s @PLL08")
    print(f"[ok] {args.out}/card_data.c")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
