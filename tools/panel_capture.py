#!/usr/bin/env python3
"""面板照片归一化 + 网格取样（OpenCV）。

解决的痛点：手机拍照位置/角度每次都不一样，手工对齐不可行。
流程：自动找屏体四边形 → 透视变换到标准尺寸 → 在标准图上按"已知格子数"微调网格 → 取样。

用法：
    ./.venv/bin/python tools/panel_capture.py images/xxx.jpg --cols 8 --rows 6 -o out/probe/matrix
    ./.venv/bin/python tools/panel_capture.py images/yyy.jpg --cols 6 --rows 4 --compare out/probe/palette24/cells.json
    ./.venv/bin/python tools/panel_capture.py images/zzz.jpg --cols 8 --rows 6 --corners "190,180 1140,175 1150,1540 185,1545"

输出：
    <out>/normalized.png   透视校正后的标准图（1200x1600 或按目标比例）
    <out>/overlay.png      取样点叠加图（人眼复核用）
    <out>/cells.json       每个格子的中位 RGB
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import cv2
import numpy as np

NORM_W, NORM_H = 1200, 1600          # 标准尺寸（与面板一致）


# ---------------------------------------------------------------- 找四边形
def order_quad(pts: np.ndarray) -> np.ndarray:
    """把 4 点排成 左上/右上/右下/左下。"""
    pts = pts.reshape(4, 2).astype(np.float32)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)],
                     pts[np.argmax(s)], pts[np.argmax(d)]], dtype=np.float32)


def quad_candidates(img: np.ndarray) -> list[tuple[str, np.ndarray]]:
    h, w = img.shape[:2]
    out: list[tuple[str, np.ndarray]] = []
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)

    # --- 方法 A：Canny 边缘找最大四边形 ---
    edges = cv2.Canny(blur, 30, 90)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=2)
    cnts, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cnts = sorted(cnts, key=cv2.contourArea, reverse=True)[:8]
    for c in cnts:
        area = cv2.contourArea(c)
        if area < 0.12 * w * h:
            continue
        peri = cv2.arcLength(c, True)
        for eps in (0.02, 0.04, 0.06):
            ap = cv2.approxPolyDP(c, eps * peri, True)
            if len(ap) == 4:
                out.append(("canny", order_quad(ap)))
                break
        rect = cv2.minAreaRect(c)
        out.append(("canny-rect", order_quad(cv2.boxPoints(rect))))

    # --- 方法 B：高饱和度区域（彩色网格） ---
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    sat_mask = ((hsv[..., 1] > 60) & (hsv[..., 2] > 40)).astype(np.uint8) * 255
    sat_mask = cv2.morphologyEx(sat_mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    cnts, _ = cv2.findContours(sat_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if cnts:
        c = max(cnts, key=cv2.contourArea)
        if cv2.contourArea(c) > 0.10 * w * h:
            rect = cv2.minAreaRect(c)
            out.append(("sat-rect", order_quad(cv2.boxPoints(rect))))

    # --- 方法 C：暗部（黑格/分隔线）+ 彩色，一起当作面板内容 ---
    dark = (gray < 90).astype(np.uint8) * 255
    content = cv2.bitwise_or(dark, sat_mask)
    content = cv2.morphologyEx(content, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    cnts, _ = cv2.findContours(content, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if cnts:
        c = max(cnts, key=cv2.contourArea)
        if cv2.contourArea(c) > 0.10 * w * h:
            rect = cv2.minAreaRect(c)
            out.append(("content-rect", order_quad(cv2.boxPoints(rect))))
    return out


def warp(img: np.ndarray, quad: np.ndarray) -> np.ndarray:
    dst = np.array([[0, 0], [NORM_W - 1, 0], [NORM_W - 1, NORM_H - 1], [0, NORM_H - 1]], dtype=np.float32)
    m = cv2.getPerspectiveTransform(quad, dst)
    return cv2.warpPerspective(img, m, (NORM_W, NORM_H), flags=cv2.INTER_AREA)


# ---------------------------------------------------------------- 网格微调
def sample(norm: np.ndarray, box, cols: int, rows: int, margin: float = 0.32) -> np.ndarray:
    x0, x1, y0, y1 = box
    cw, ch = (x1 - x0) / cols, (y1 - y0) / rows
    out = np.zeros((rows, cols, 3), np.float32)
    for r in range(rows):
        for c in range(cols):
            xa = int(x0 + c * cw + cw * (0.5 - margin / 2))
            xb = int(x0 + c * cw + cw * (0.5 + margin / 2))
            ya = int(y0 + r * ch + ch * (0.5 - margin / 2))
            yb = int(y0 + r * ch + ch * (0.5 + margin / 2))
            xa, xb = max(0, xa), min(NORM_W, max(xb, xa + 1))
            ya, yb = max(0, ya), min(NORM_H, max(yb, ya + 1))
            patch = norm[ya:yb, xa:xb].reshape(-1, 3)
            out[r, c] = np.median(patch, axis=0)
    return out


def fit_cost(norm: np.ndarray, box, cols: int, rows: int) -> float:
    x0, x1, y0, y1 = box
    if x1 - x0 < 40 or y1 - y0 < 40:
        return 1e9
    cells = sample(norm, box, cols, rows, margin=0.6)
    return float(cells.reshape(-1, 3).std(axis=0).sum())  # 占位，下面用逐格方差


def grid_score(norm: np.ndarray, box, cols: int, rows: int) -> float:
    """逐格内部标准差之和：网格对齐越好，这个值越小。"""
    x0, x1, y0, y1 = box
    cw, ch = (x1 - x0) / cols, (y1 - y0) / rows
    tot = 0.0
    for r in range(rows):
        for c in range(cols):
            xa = int(x0 + c * cw + cw * 0.28); xb = int(x0 + c * cw + cw * 0.72)
            ya = int(y0 + r * ch + ch * 0.28); yb = int(y0 + r * ch + ch * 0.72)
            xa, xb = max(0, xa), min(NORM_W, max(xb, xa + 1))
            ya, yb = max(0, ya), min(NORM_H, max(yb, ya + 1))
            p = norm[ya:yb, xa:xb].reshape(-1, 3)
            if p.size:
                tot += float(p.std(axis=0).sum())
    return tot / (cols * rows)


def refine_box(norm: np.ndarray, cols: int, rows: int, start=(-0.06, 1.06, -0.06, 1.06)) -> tuple:
    """在归一化图里找网格边界：坐标下降，最小化逐格方差。"""
    lo = [start[0] * NORM_W, start[1] * NORM_W, start[2] * NORM_H, start[3] * NORM_H]
    box = [0.0, float(NORM_W), 0.0, float(NORM_H)]
    step = 60.0
    best = grid_score(norm, box, cols, rows)
    for _ in range(6):
        improved = False
        for i in range(4):
            for delta in (-step, step, -step / 2, step / 2):
                cand = list(box)
                cand[i] += delta
                if cand[1] - cand[0] < NORM_W * 0.5 or cand[3] - cand[2] < NORM_H * 0.5:
                    continue
                s = grid_score(norm, cand, cols, rows)
                if s < best - 1e-3:
                    best, box, improved = s, cand, True
        if not improved:
            step /= 2
            if step < 2:
                break
    return tuple(box), best


# ---------------------------------------------------------------- 颜色
def bgr_to_lab(bgr: np.ndarray) -> np.ndarray:
    rgb = bgr[..., ::-1].astype(np.float64) / 255.0
    c = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def de00(l1, l2) -> float:
    L1, a1, b1 = l1; L2, a2, b2 = l2
    C1, C2 = np.hypot(a1, b1), np.hypot(a2, b2)
    Cb = (C1 + C2) / 2
    G = 0.5 * (1 - np.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7))) if Cb > 0 else 0.0
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1p = np.degrees(np.arctan2(b1, a1p)) % 360
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360
    dLp, dCp = L2 - L1, C2p - C1p
    if C1p * C2p == 0:
        dhp = 0.0
    else:
        dhp = h2p - h1p
        dhp = dhp - 360 if dhp > 180 else (dhp + 360 if dhp < -180 else dhp)
    dHp = 2 * np.sqrt(C1p * C2p) * np.sin(np.radians(dhp / 2))
    Lbp, Cbp = (L1 + L2) / 2, (C1p + C2p) / 2
    if C1p * C2p == 0:
        hbp = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hbp = (h1p + h2p) / 2
    elif h1p + h2p < 360:
        hbp = (h1p + h2p + 360) / 2
    else:
        hbp = (h1p + h2p - 360) / 2
    T = (1 - 0.17 * np.cos(np.radians(hbp - 30)) + 0.24 * np.cos(np.radians(2 * hbp))
         + 0.32 * np.cos(np.radians(3 * hbp + 6)) - 0.20 * np.cos(np.radians(4 * hbp - 63)))
    dtheta = 30 * np.exp(-((hbp - 275) / 25) ** 2)
    Rc = 2 * np.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7)) if Cbp > 0 else 0.0
    Sl = 1 + (0.015 * (Lbp - 50) ** 2) / np.sqrt(20 + (Lbp - 50) ** 2)
    Sc, Sh = 1 + 0.045 * Cbp, 1 + 0.015 * Cbp * T
    Rt = -np.sin(np.radians(2 * dtheta)) * Rc
    return float(np.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh)))



# ---------------------------------------------------------------- ArUco 路径
def detect_markers(img: np.ndarray) -> dict[int, np.ndarray]:
    dic = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    params = cv2.aruco.DetectorParameters()
    det = cv2.aruco.ArucoDetector(dic, params)
    corners, ids, _ = det.detectMarkers(img)
    out = {}
    if ids is not None:
        for c, i in zip(corners, ids.ravel()):
            out[int(i)] = c.reshape(4, 2)
    return out


def run_layout(img: np.ndarray, args) -> int:
    """用四角 ArUco 标记做透视归一化，再按 layout.json 的格子坐标取样。"""
    layout = json.load(open(args.layout))
    centers = {int(k): np.array(v, np.float32) for k, v in layout["marker_centers"].items()}
    found = detect_markers(img)
    print(f"[aruco] 检测到 {sorted(found)}  (期望 {sorted(centers)})")
    missing = [k for k in centers if k not in found]
    have = [k for k in sorted(centers) if k in found]
    if len(have) < 3:
        print(f"[aruco] 只找到 {have}，退回自动找轮廓", file=sys.stderr)
        return 1

    src = np.array([centers[k] for k in have], np.float32)
    dst = np.array([found[k].mean(axis=0) for k in have], np.float32)
    if missing:
        # 三点仿射兜底（透视很小，四角误差 < 半个格子）
        Hm = np.eye(3, dtype=np.float64)
        Hm[:2] = cv2.getAffineTransform(src[:3], dst[:3])
        print(f"[aruco] 缺 {missing}，改用三点仿射估计")
    else:
        Hm = cv2.getPerspectiveTransform(src, dst)

    # 方向自检：layout 里 id0 在左上；反算它在照片里的位置
    tl = cv2.perspectiveTransform(np.array([[[centers[0][0], centers[0][1]]]], np.float32), Hm)[0, 0]
    print(f"[aruco] id0(左上) 在照片中的位置 = ({tl[0]:.0f}, {tl[1]:.0f})，图像 {img.shape[1]}x{img.shape[0]}")
    if tl[0] > img.shape[1] / 2 and tl[1] > img.shape[0] / 2:
        print("[aruco] !! id0 落在右下 → 画面是 180° 旋转的")

    norm = cv2.warpPerspective(img, np.linalg.inv(Hm), (layout["w"], layout["h"]), flags=cv2.INTER_AREA)
    os.makedirs(args.out, exist_ok=True)
    cv2.imwrite(os.path.join(args.out, "normalized.png"), norm)

    rows, cols = layout["rows"], layout["cols"]
    cells = np.zeros((rows, cols, 3), np.float32)
    ov = norm.copy()
    for cell in layout["cells"]:
        x0, y0, x1, y1 = cell["rect"]
        px, py = (x1 - x0) // 4, (y1 - y0) // 4
        patch = norm[y0 + py:y1 - py, x0 + px:x1 - px].reshape(-1, 3)
        cells[cell["r"], cell["c"]] = np.median(patch, axis=0)
        cv2.rectangle(ov, (x0, y0), (x1, y1), (0, 0, 255), 2)
        cv2.putText(ov, str(cell["index"]), (x0 + 6, y0 + 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
    cv2.imwrite(os.path.join(args.out, "overlay.png"), ov)

    rgb = cells[..., ::-1]
    print("\n[取样] 每格中位 RGB（行=先验，列=编辑码）")
    for r in range(rows):
        print(f"  r{r}: " + " | ".join(f"{int(v[0]):3d},{int(v[1]):3d},{int(v[2]):3d}" for v in rgb[r]))

    data = {"image": args.image, "method": "aruco", "layout": args.layout,
            "cols": cols, "rows": rows,
            "cells": [[[int(x) for x in rgb[r][c]] for c in range(cols)] for r in range(rows)],
            "cells_meta": layout["cells"]}
    with open(os.path.join(args.out, "cells.json"), "w") as f:
        json.dump(data, f, indent=1)
    print(f"\n[写出] {args.out}/normalized.png overlay.png cells.json")

    flat = bgr_to_lab(cells).reshape(-1, 3)
    n = len(flat)
    mind = min(de00(flat[a], flat[b]) for a in range(n) for b in range(a + 1, n))
    print(f"[色数] {n} 格中最小相邻 ΔE00（全局两两）= {mind:.1f}")
    return 0


# ---------------------------------------------------------------- 主流程
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--cols", type=int, default=None)
    ap.add_argument("--rows", type=int, default=None)
    ap.add_argument("-o", "--out", default="out/probe/capture")
    ap.add_argument("--corners", default=None, help='"x,y x,y x,y x,y" 手动给四角（左上起顺时针）')
    ap.add_argument("--compare", default=None, help="参考 cells.json，打印逐格 ΔE")
    ap.add_argument("--layout", default=None, help="make_chart.py 生成的 layout.json（用 ArUco 自动对齐）")
    args = ap.parse_args()

    img = cv2.imread(args.image)
    if img is None:
        print(f"读不到图片: {args.image}", file=sys.stderr)
        return 2

    if args.layout:
        return run_layout(img, args)
    if not args.cols or not args.rows:
        print("--cols/--rows 必填（除非用 --layout）", file=sys.stderr)
        return 2

    if args.corners:
        pts = [tuple(map(float, p.split(","))) for p in args.corners.replace(", ", ",").split()]
        cands = [("manual", np.array(pts, np.float32))]
    else:
        cands = quad_candidates(img)
    if not cands:
        print("没找到屏体四边形，请用 --corners 手动指定四角", file=sys.stderr)
        return 1

    best = None
    for name, quad in cands:
        norm = warp(img, quad)
        box, score = refine_box(norm, args.cols, args.rows)
        if best is None or score < best[0]:
            best = (score, name, quad, norm, box)
        print(f"  候选 {name:14s} quad={quad.astype(int).tolist()}  grid score={score:6.2f}")

    score, name, quad, norm, box = best
    print(f"\n[选定] {name}  score={score:.2f}")
    print(f"[网格] x {box[0]:.0f}..{box[1]:.0f}  y {box[2]:.0f}..{box[3]:.0f}")

    cells = sample(norm, box, args.cols, args.rows)
    rgb = cells[..., ::-1]

    print("\n[取样] 每格中位 RGB")
    for r in range(args.rows):
        print(f"  r{r}: " + " | ".join(f"{int(v[0]):3d},{int(v[1]):3d},{int(v[2]):3d}" for v in rgb[r]))

    os.makedirs(args.out, exist_ok=True)
    cv2.imwrite(os.path.join(args.out, "normalized.png"), norm)
    ov = norm.copy()
    cw = (box[1] - box[0]) / args.cols
    chh = (box[3] - box[2]) / args.rows
    for r in range(args.rows):
        for c in range(args.cols):
            cx = int(box[0] + (c + 0.5) * cw)
            cy = int(box[2] + (r + 0.5) * chh)
            cv2.circle(ov, (cx, cy), 7, (0, 0, 255), -1)
            cv2.putText(ov, f"{r},{c}", (cx - 18, cy - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 255), 1)
    cv2.imwrite(os.path.join(args.out, "overlay.png"), ov)

    data = {"image": args.image, "method": name, "quad": quad.astype(int).tolist(),
            "box": [float(v) for v in box], "cols": args.cols, "rows": args.rows,
            "cells": [[[int(x) for x in rgb[r][c]] for c in range(args.cols)] for r in range(args.rows)]}
    with open(os.path.join(args.out, "cells.json"), "w") as f:
        json.dump(data, f, indent=1)
    print(f"\n[写出] {args.out}/normalized.png overlay.png cells.json")

    if args.compare:
        ref = json.load(open(args.compare))["cells"]
        rlab = bgr_to_lab(np.array(ref, np.float32)[..., ::-1])
        mlab = bgr_to_lab(cells)
        ds = [de00(rlab[r][c], mlab[r][c]) for r in range(args.rows) for c in range(args.cols)]
        print(f"\n[比对] vs {args.compare}: 中位 ΔE00 = {np.median(ds):.1f}, 最大 = {max(ds):.1f}")
        for r in range(args.rows):
            print("  " + " ".join(f"{de00(rlab[r][c], mlab[r][c]):5.1f}" for c in range(args.cols)))

    flat = bgr_to_lab(cells).reshape(-1, 3)
    n = len(flat)
    mind = min(de00(flat[a], flat[b]) for a in range(n) for b in range(a + 1, n))
    print(f"[色数] {n} 格中最小相邻 ΔE00（全局两两）= {mind:.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
