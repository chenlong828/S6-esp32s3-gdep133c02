#!/usr/bin/env python3
"""把一轮实验存档成自包含的目录：波形表 + 版面 + 轨迹清单 + 实测色。

用法：
    ./.venv/bin/python tools/archive_round.py <轮次名> [--cells out/probe/XX/cells.json]

产物：out/rounds/<轮次名>/
    t2.bin t3.bin layout.json   （直接从 firmware/lut_probe/main/chart 复制）
    waveforms.txt               （两张表反解成人可读轨迹）
    cells.json / colors.csv     （若给了 --cells）
    meta.json                   （时间戳、帧数、电荷校验）
"""
from __future__ import annotations
import argparse, json, os, shutil, sys, datetime
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                ".cache-cad/ref/epaper-lut-research/tools"))
from epdlut import s6, lint

PWR = "0F 00 28 2C 28 38"
CHART = "firmware/lut_probe/main/chart"

def describe(path, label):
    e = open(path, "rb").read()
    out = [f"### {label}（{len(e)} B）"]
    if len(e) < 800:
        out.append("（文件不足 800 B，跳过解码）"); return out, None
    d = s6.decode_table(e[:800])
    out.append(f"刷新帧数 = {d.refresh_frames()}   块帧数 = {d.block_frames()}")
    r = lint.lint_s6(e[:800], panel="7.09", pwr=PWR, pll=0x08, cdi=0xF7, codes=[1,2,3,4,5,6,7])
    out.append(f"lint = {'PASS' if r['pass'] else 'FAIL'} {r['fail']}")
    out.append("")
    out.append("| 码 | 轨迹 | 帧数 |")
    out.append("|---|---|---|")
    for k in range(8):
        segs = s6.segments(e[:800], k)
        txt = " ".join(f"{lv or '0'}×{n}" for lv, n in segs) if segs else "（空 = 保持）"
        out.append(f"| {k} | {txt} | {d.block_frames()[k]} |")
    return out, d.refresh_frames()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--cells", default=None)
    a = ap.parse_args()
    dst = os.path.join("out/rounds", a.name)
    os.makedirs(dst, exist_ok=True)
    files = {}
    for f in ("t2.bin", "t3.bin", "layout.json"):
        src = os.path.join(CHART, f)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(dst, f)); files[f] = True
        else:
            files[f] = False
    lines = [f"# 轮次 `{a.name}` 的波形存档", "",
             f"> 存档时间 {datetime.datetime.now().isoformat(timespec='seconds')}", ""]
    meta = {"name": a.name, "archived": datetime.datetime.now().isoformat(timespec="seconds"), "tables": {}}
    for f, label in (("t2.bin", "第 2 遍表"), ("t3.bin", "第 3 遍表")):
        p = os.path.join(dst, f)
        if os.path.exists(p):
            out, n = describe(p, label)
            lines += out + [""]
            meta["tables"][f] = {"frames": n}
    open(os.path.join(dst, "waveforms.txt"), "w").write("\n".join(lines) + "\n")
    if a.cells and os.path.exists(a.cells):
        shutil.copy(a.cells, os.path.join(dst, "cells.json"))
        d = json.load(open(a.cells))
        rows = ["r,c,prior,edit,third,R,G,B"]
        for cell, rgb in zip(d.get("cells_meta", []), sum(d["cells"], [])):
            rows.append(f"{cell['r']},{cell['c']},{cell['prior']},{cell['edit']},{cell.get('third',False)},"
                        + ",".join(str(int(v)) for v in rgb))
        open(os.path.join(dst, "colors.csv"), "w").write("\n".join(rows) + "\n")
        meta["cells"] = len(sum(d["cells"], []))
    json.dump(meta, open(os.path.join(dst, "meta.json"), "w"), indent=1)
    print(f"[ok] {dst}: " + ", ".join(k for k, v in files.items() if v)
          + (f"  + {meta.get('cells','0')} 个实测色" if meta.get("cells") else ""))

if __name__ == "__main__":
    raise SystemExit(main())
