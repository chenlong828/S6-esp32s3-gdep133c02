#!/usr/bin/env python3
"""抓 ESP32-S3（USB-Serial-JTAG）串口输出，可通过 DTR/RTS 复位后从头抓。

用法：
    ./.venv/bin/python tools/serial_capture.py -p /dev/cu.usbmodem1101 \
        -o out/probe/serial.log --seconds 40 --marker "PROBE END" --reset
"""
from __future__ import annotations

import argparse
import sys
import time

import serial


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-p", "--port", default="/dev/cu.usbmodem1101")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--seconds", type=float, default=40.0)
    ap.add_argument("--marker", default=None)
    ap.add_argument("--reset", action="store_true")
    args = ap.parse_args()

    ser = serial.Serial(args.port, 115200, timeout=0.2)
    time.sleep(0.2)

    if args.reset:
        # USB-Serial-JTAG: RTS -> EN, DTR -> IO0。EN 低电平复位，松开后正常启动。
        ser.setDTR(False)
        ser.setRTS(True)
        time.sleep(0.15)
        ser.setRTS(False)
        time.sleep(0.1)

    ser.reset_input_buffer()

    t0 = time.time()
    buf = bytearray()
    with open(args.out, "wb") as f:
        while time.time() - t0 < args.seconds:
            chunk = ser.read(4096)
            if chunk:
                f.write(chunk)
                f.flush()
                buf += chunk
                if args.marker and args.marker.encode() in buf:
                    break
    ser.close()

    text = buf.decode("utf-8", "replace")
    print(f"[capture] {len(buf)} bytes -> {args.out}")
    print(f"[capture] 行数 {text.count(chr(10))}, 结束标记 {'已命中' if args.marker and args.marker in text else '未命中'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
