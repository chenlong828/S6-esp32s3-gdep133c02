#!/usr/bin/env python3
"""解析 lut_probe 串口日志：把 [HEX] 行拼回二进制，落到 out/probe/*.bin。

用法：
    ./.venv/bin/python tools/probe_parse.py serial.log [-o out/probe]

串口日志格式（firmware/lut_probe/main/main.c）：
    [SUM] <label> len=NN nz=.. ff=.. z=.. hash=XXXXXXXX head=....
    [HEX] <label> @<off>: HH HH ...
"""
from __future__ import annotations

import argparse
import os
import re
import sys

HEX_RE = re.compile(r"^\[HEX\] (\S+) @(\d+):((?: [0-9A-F]{2})+)\s*$")
SUM_RE = re.compile(r"^\[SUM\] (\S+)\s+len=\s*(\d+).*?nz=\s*(\d+).*?ff=\s*(\d+)")


def parse(path: str) -> dict:
    bufs: dict[str, dict[int, bytes]] = {}
    lens: dict[str, int] = {}
    for line in open(path, "r", errors="replace"):
        m = HEX_RE.match(line)
        if m:
            label, off, body = m.group(1), int(m.group(2)), m.group(3).split()
            bufs.setdefault(label, {})[off] = bytes(int(x, 16) for x in body)
            continue
        m = SUM_RE.match(line)
        if m:
            lens[m.group(1)] = int(m.group(2))

    out = {}
    for label, chunks in bufs.items():
        total = max(chunks) + len(chunks[max(chunks)])
        blob = bytearray(total)
        for off, data in chunks.items():
            blob[off:off + len(data)] = data
        out[label] = bytes(blob)
    return out, lens


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("-o", "--outdir", default="out/probe")
    args = ap.parse_args()

    if not os.path.exists(args.log):
        print(f"日志不存在: {args.log}", file=sys.stderr)
        return 2

    blobs, lens = parse(args.log)
    if not blobs:
        print("没有解析到 [HEX] 行", file=sys.stderr)
        return 1

    os.makedirs(args.outdir, exist_ok=True)
    print(f"{'label':<16} {'bytes':>6} {'nz':>5} {'ff':>5} {'uniq':>5}  写出")
    for label in sorted(blobs):
        b = blobs[label]
        nz = sum(1 for x in b if x)
        ff = sum(1 for x in b if x == 0xFF)
        uniq = len(set(b))
        path = os.path.join(args.outdir, f"{label}.bin")
        with open(path, "wb") as f:
            f.write(b)
        print(f"{label:<16} {len(b):>6} {nz:>5} {ff:>5} {uniq:>5}  {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
