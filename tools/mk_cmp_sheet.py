#!/usr/bin/env python3
"""把多个抖动变体拼成对照图（整图缩略 / 1:1 细节裁切）。

用法：
    ./.venv/bin/python tools/mk_cmp_sheet.py full   # 缩略整图 3 联
    ./.venv/bin/python tools/mk_cmp_sheet.py crop   # 1:1 细节 4 联
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
CMP = ROOT / "out/calib/cmp"
SRC = ROOT / "out/calib/cmp/src.png"


def font(sz: int):
    for p in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf",
              "/System/Library/Fonts/Supplemental/Arial.ttf"):
        if Path(p).exists():
            return ImageFont.truetype(p, sz)
    return ImageFont.load_default()


def label(im: Image.Image, text: str, sz: int = 16) -> Image.Image:
    im = im.convert("RGB")
    h = sz + 10
    out = Image.new("RGB", (im.width, im.height + h), "white")
    out.paste(im, (0, h))
    d = ImageDraw.Draw(out)
    d.text((4, 2), text, font=font(sz), fill="black")
    return out


def pick_crop(src: np.ndarray, size: int) -> tuple[int, int]:
    """挑一块"有平滑渐变 + 有细节"的区域：8x8 下采样后方差高、均值在中段。"""
    g = src.mean(2)
    h, w = g.shape
    step = size // 2
    best, bx, by = -1, 0, 0
    for y in range(0, h - size - 1, step):
        for x in range(0, w - size - 1, step):
            blk = g[y:y + size, x:x + size]
            small = np.asarray(Image.fromarray(blk.astype(np.uint8)).resize((16, 16)))
            v = float(small.std())
            mid = 1.0 - abs(float(small.mean()) - 128) / 128
            score = v * mid
            if score > best:
                best, bx, by = score, x, y
    return bx, by


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "full"
    if not SRC.exists():
        src = Image.open(ROOT / "images/DSCF1226.jpeg").convert("RGB")
        src = src.rotate(-90, expand=True)
        src = src.resize((1200, 1600), Image.LANCZOS)
        src.save(SRC)
    src = Image.open(SRC).convert("RGB")

    if mode == "full":
        names = [("6c_fs_ser", "6 色 FS 蛇形（现管线）"),
                 ("64c_fs_raster", "64 色 FS 逐行（真机刷过）"),
                 ("64c_fs_ser", "64 色 FS 蛇形+钳位")]
        tw, th = 300, 400
        panels = [label(src.resize((tw, th), Image.LANCZOS), "源图（映射到屏色）")]
        for n, t in names:
            p = CMP / f"{n}.png"
            panels.append(label(Image.open(p).resize((tw, th), Image.LANCZOS), t))
        sheet = Image.new("RGB", (tw * len(panels), th + 26), "white")
        for i, p in enumerate(panels):
            sheet.paste(p, (i * tw, 0))
        sheet.save(CMP / "sheet_full.png")
        print("wrote", CMP / "sheet_full.png", sheet.size)
        return 0

    if mode == "crop":
        arr = np.asarray(src)
        x, y = pick_crop(arr, 360)
        print("crop at", x, y)
        names = [("6c_fs_ser", "6 色 FS 蛇形"),
                 ("64c_fs_raster", "64 色 FS 逐行"),
                 ("64c_fs_ser", "64 色 FS 蛇形"),
                 ("64c_pairmix", "64 色 两点混合")]
        size = 300
        panels = [label(src.crop((x, y, x + size, y + size)), "源图")]
        for n, t in names:
            im = Image.open(CMP / f"{n}.png").crop((x, y, x + size, y + size))
            panels.append(label(im, t))
        sheet = Image.new("RGB", (size * len(panels), size + 26), "white")
        for i, p in enumerate(panels):
            sheet.paste(p, (i * size, 0))
        sheet.save(CMP / "sheet_crop.png")
        # 2 倍放大版（看颗粒形状）
        big = sheet.resize((sheet.width * 2, sheet.height * 2), Image.NEAREST)
        big.save(CMP / "sheet_crop_2x.png")
        print("wrote", CMP / "sheet_crop.png", sheet.size)
        return 0

    print("mode must be full|crop")
    return 1


if __name__ == "__main__":
    sys.exit(main())
