#!/usr/bin/env python3
"""调色板抖动库：把照片量化到一块固定调色板，并给出量化质量的量化指标。

为什么要这个文件：屏上只有几十个"原生色"，中间色全部靠抖动（空间混色）逼近。
6 色和 64 色两套管线此前各自写死在不同脚本里，没法在同等条件下对比。这里把
"几何 + 调色板 + 抖动算法 + 指标" 拆成可组合的四件事，便于做对照实验。

四类抖动：
    nearest   只取最近色，不抖动（基线：色块化到什么程度）
    fs        Floyd–Steinberg 误差扩散（6 色管线用的就是这个）
    ordered   Bayer 有序抖动（阈值数组，无方向性伪影）
    pairmix   两点混合（Knoll/Yliluoma 思路）：对每个目标色找最近的两个调色板色
              以及它们的混合比例，再用蓝噪声阈值决定该像素取哪一个。
              这就是"用范围拟合逼近颜色"的严格实现。

色彩空间：rgb（欧氏距离，6 色管线）或 lab（CIE76 欧氏距离，64 色管线后一版）。

用法（库）：
    pal = load_palette('6c')                     # 或 ('image', path) / ('card', path)
    idx = fs(index_image_rgb, pal, serpentine=True, space='rgb')
    stats = metrics(rgb, pal[idx], pal)
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

# ---------------------------------------------------------------- 调色板

# host/e6_convert.py 里 6 色管线的 REAL_PALETTE（官网工具口径，非实测）
PALETTE_6C = np.array([
    [255, 255, 255],   # 白
    [0, 0, 0],         # 黑
    [160, 32, 32],     # 红
    [240, 224, 80],    # 黄
    [80, 128, 184],    # 蓝
    [96, 128, 80],     # 绿
], dtype=np.float32)

PALETTE_6C_NAMES = ["白", "黑", "红", "黄", "蓝", "绿"]


def load_palette(spec: str, **kw) -> tuple[np.ndarray, list[str]]:
    """spec: '6c' | '64c'（面板实测）| 'file:<path>'（RGB 列表 json）"""
    if spec == "6c":
        return PALETTE_6C.copy(), list(PALETTE_6C_NAMES)
    if spec == "6cp":
        rgb = np.array(json.load(open("out/calib/palette6_panel.json"))["palette_rgb"], dtype=np.float32)
        return rgb, ["白", "黑", "红", "黄", "蓝", "绿"]
    if spec == "64c":
        # P64C 色卡上量到的 64 个屏上色（8x8，行优先）
        cells = json.load(open(kw.pop("cells", "out/probe/CP64C/cells.json")))["cells"]
        rgb = np.array(cells, dtype=np.float32).reshape(-1, 3)
        return rgb, [f"P64C[{i}]" for i in range(len(rgb))]
    if spec.startswith("file:"):
        rgb = np.array(json.load(open(spec[5:]))["palette_rgb"], dtype=np.float32)
        return rgb, [f"P[{i}]" for i in range(len(rgb))]
    raise ValueError(f"unknown palette spec {spec!r}")


# ---------------------------------------------------------------- 色彩空间

def rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """HxWx3 / Nx3 的 0..255 RGB → Lab（L 0..100）。"""
    arr = np.asarray(rgb)
    flat = arr.reshape(-1, 3).astype(np.float32)
    lab = cv2.cvtColor(flat.reshape(-1, 1, 3).astype(np.uint8), cv2.COLOR_RGB2LAB)
    lab = lab.reshape(-1, 3).astype(np.float32)
    lab[:, 0] *= 100.0 / 255.0
    lab[:, 1] -= 128.0
    lab[:, 2] -= 128.0
    return lab.reshape(arr.shape)


def lab_to_rgb(lab: np.ndarray) -> np.ndarray:
    """Lab（L 0..100）→ 0..255 RGB。"""
    a = np.asarray(lab, np.float32).copy()
    a[..., 0] *= 255.0 / 100.0
    a[..., 1:] += 128.0
    img = np.clip(a, 0, 255).astype(np.uint8).reshape(-1, 1, 3)
    return cv2.cvtColor(img, cv2.COLOR_LAB2RGB).reshape(lab.shape).astype(np.float32)


def _white_point(pal_lab: np.ndarray) -> np.ndarray:
    """调色板里的"白"：最亮的一批里彩度最低的那个（不能取 argmax(L)，那是黄）。"""
    order = np.argsort(pal_lab[:, 0])[-8:]
    cand = pal_lab[order]
    c = np.hypot(cand[:, 1], cand[:, 2])
    return cand[int(np.argmin(c))]


def gamut_map(rgb: np.ndarray, pal: np.ndarray, l_pct=(1, 99), chroma: bool = True,
              wb: bool = False, mode: str = "clip") -> np.ndarray:
    """把源图的色域压到调色板实际能达到的范围里。

    为什么必须做：调色板的色域（凸包）比图像小的时候，误差扩散在边界上"撞墙"——
    误差压不进去，整片区域就吸附到最边上的那个色，看起来是一块块色块。
    把 L 与彩度线性映射进调色板范围，等于让抖动从一开始就在可达范围内工作。
    """
    src = rgb_to_lab(rgb)
    p = rgb_to_lab(pal)
    L0, L1 = np.percentile(src[..., 0], l_pct)
    P0, P1 = float(p[:, 0].min()), float(p[:, 0].max())
    if mode == "clip":
        # 黑点锚定：图像本身比屏黑还暗时不要"抬"（抬了整张图会发灰），钳到屏黑；
        # 只把顶部按比例拉到屏白。这是物理上忠实的那一支。
        a = max(float(L0), P0)
        b = max(float(L1), a + 1e-3)
        k = (P1 - P0) / (b - a)
    else:
        # 'stretch'：黑白点都铺满调色板范围（图像本身没有纯黑/纯白时适用）
        a = float(L0)
        k = (P1 - P0) / max(float(L1) - a, 1e-6)
    out = src.copy()
    out[..., 0] = np.clip((src[..., 0] - a) * k + P0, P0, P1)
    w = _white_point(p) if (wb or chroma) else None
    if wb:
        # 白点归一：把屏上"最亮的近中性色"的偏色扣掉

        out[..., 1] -= w[1]
        out[..., 2] -= w[2]
    if chroma:
        cs = np.hypot(out[..., 1], out[..., 2])
        pw = p[:, 1:] - (w[1:] if wb else 0.0)
        ps = np.hypot(pw[:, 0], pw[:, 1])
        kc = min(1.0, float(np.percentile(ps, 99)) / max(float(np.percentile(cs, 99)), 1e-6))
        out[..., 1:] *= kc
    return lab_to_rgb(out)


def scale_L(rgb: np.ndarray, k: float) -> np.ndarray:
    """只按白点缩放 L*（复刻真机那一版的做法：L *= 屏白L/100）。"""
    lab = rgb_to_lab(rgb)
    lab[..., 0] *= k
    return lab_to_rgb(lab)


def gamma_L(rgb: np.ndarray, g: float) -> np.ndarray:
    """对 L* 做幂变换（曝光补偿）：g<1 提亮暗部，g>1 压暗。"""
    lab = rgb_to_lab(rgb)
    lab[..., 0] = 100.0 * (np.clip(lab[..., 0], 0, 100) / 100.0) ** g
    return lab_to_rgb(lab)


def subset_palette(pal: np.ndarray, n: int) -> np.ndarray:
    """最远点采样，从调色板里挑 n 个分布最开的颜色。"""
    lab = rgb_to_lab(pal)
    keep = [0]
    d = np.sqrt(((lab - lab[0]) ** 2).sum(1))
    for _ in range(n - 1):
        i = int(d.argmax())
        if i in keep:
            break
        keep.append(i)
        d = np.minimum(d, np.sqrt(((lab - lab[i]) ** 2).sum(1)))
    return pal[keep]


def de76(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """CIE76 色差（Lab 欧氏距离），逐元素。"""
    return np.sqrt(((np.asarray(a, np.float32) - np.asarray(b, np.float32)) ** 2).sum(-1))


# 工作空间的范围：LUT 网格覆盖范围（两侧各留一点余量，减少边界查表误差）
_SPACE_RANGE = {
    "rgb": ((-16.0, 271.0), (-16.0, 271.0), (-16.0, 271.0)),
    "lab": ((-5.0, 105.0), (-140.0, 140.0), (-140.0, 140.0)),
}
# 误差缓冲区钳位范围（对齐 6 色管线的 Uint8ClampedArray 语义）
_CLAMP = {
    "rgb": ((0.0, 255.0), (0.0, 255.0), (0.0, 255.0)),
    "lab": ((0.0, 100.0), (-128.0, 127.0), (-128.0, 127.0)),
}


def _nearest_lut(pal: np.ndarray, space: str, levels: int = 64):
    """在 levels^3 网格上预计算最近调色板索引（每像素查表，避免 64 色内循环）。"""
    rng = _SPACE_RANGE[space]
    pal_w = pal if space == "rgb" else rgb_to_lab(pal)
    axes = [np.linspace(lo, hi, levels, dtype=np.float32) for lo, hi in rng]
    grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    idx = np.empty(len(grid), dtype=np.uint8)
    step = 8192
    for s in range(0, len(grid), step):
        chunk = grid[s:s + step]
        d = ((chunk[:, None, :] - pal_w[None, :, :]) ** 2).sum(2)
        idx[s:s + step] = d.argmin(1).astype(np.uint8)
    lut = idx.reshape(levels, levels, levels)
    # 每通道 0..255（rgb）或按 rng（lab）→ 网格坐标
    scale = np.array([(levels - 1) / (hi - lo) for lo, hi in rng], np.float32)
    off = np.array([-lo * (levels - 1) / (hi - lo) for lo, hi in rng], np.float32)
    return lut, scale, off


def _nearest_exact(px: np.ndarray, pal_w: np.ndarray) -> np.ndarray:
    """精确最近色（无抖动时用，可向量化到整幅图）。"""
    flat = px.reshape(-1, 3)
    out = np.empty(len(flat), dtype=np.uint8)
    step = 65536
    for s in range(0, len(flat), step):
        d = ((flat[s:s + step, None, :] - pal_w[None, :, :]) ** 2).sum(2)
        out[s:s + step] = d.argmin(1).astype(np.uint8)
    return out.reshape(px.shape[:2])


# ---------------------------------------------------------------- 抖动内核

KERNEL_FS = [(1, 0, 7 / 16), (-1, 1, 3 / 16), (0, 1, 5 / 16), (1, 1, 1 / 16)]
KERNEL_STUCKI = [(1, 0, 8 / 42), (2, 0, 4 / 42),
                 (-2, 1, 2 / 42), (-1, 1, 4 / 42), (0, 1, 8 / 42), (1, 1, 4 / 42), (2, 1, 2 / 42),
                 (-2, 2, 1 / 42), (-1, 2, 2 / 42), (0, 2, 4 / 42), (1, 2, 2 / 42), (2, 2, 1 / 42)]
KERNELS = {"fs": KERNEL_FS, "stucki": KERNEL_STUCKI}


def dither_nearest(rgb: np.ndarray, pal: np.ndarray, space: str = "rgb") -> np.ndarray:
    pal_w = pal if space == "rgb" else rgb_to_lab(pal)
    src = rgb if space == "rgb" else rgb_to_lab(rgb)
    return _nearest_exact(src, pal_w)


def dither_fs(rgb: np.ndarray, pal: np.ndarray, space: str = "rgb",
              serpentine: bool = True, clamp: bool = True, strength: float = 1.0,
              kernel: str = "fs", noise: float = 0.0, seed: int = 0,
              levels: int = 64, exact: bool = False, lut=None) -> np.ndarray:
    """误差扩散。语义对齐 host/e6_convert.py：inline 查表 + 逐像素串行。

    clamp=True  误差累加后把缓冲区钳位到 0..255（对应 JS Uint8ClampedArray）
    strength    误差增益；>1 会把误差放大、逼出更多中间色（对抗色块化）
    noise       量化前叠加的高斯噪声幅度（以调色板最小间距为单位）
    """
    h, w = rgb.shape[:2]
    pal_w = pal if space == "rgb" else rgb_to_lab(pal)
    n_pal = len(pal_w)
    exact = exact or (n_pal <= 16 and lut is None)   # 少色时直接算距离，语义与 6 色管线逐位一致
    if not exact:
        if lut is None:
            lut, scale, off = _nearest_lut(pal, space, levels)
        else:
            lut, scale, off = lut
    src = rgb if space == "rgb" else rgb_to_lab(rgb)

    lo3 = np.array([lo for lo, _ in _CLAMP[space]], np.float32)
    hi3 = np.array([hi for _, hi in _CLAMP[space]], np.float32)
    buf = np.clip(src, lo3, hi3).astype(np.float32).reshape(-1).copy()
    if noise:
        rng = np.random.default_rng(seed)
        buf += (rng.standard_normal(buf.size) * noise).astype(np.float32)
    out = np.empty(h * w, dtype=np.uint8)
    ker = KERNELS[kernel]
    lut_flat = lut.reshape(-1) if not exact else None
    lo0, lo1, lo2 = (lo for lo, _ in _CLAMP[space])
    hi0, hi1, hi2 = (hi for _, hi in _CLAMP[space])

    if not exact:
        sc0, sc1, sc2 = scale.tolist()
        of0, of1, of2 = off.tolist()
    lv = levels
    pr, pg, pb = pal_w[:, 0].tolist(), pal_w[:, 1].tolist(), pal_w[:, 2].tolist()

    def qidx(v: float, k: int) -> int:
        t = v * (sc0 if k == 0 else (sc1 if k == 1 else sc2))
        t += (of0 if k == 0 else (of1 if k == 1 else of2))
        q = int(t)
        return 0 if q < 0 else (lv - 1 if q >= lv else q)

    for y in range(h):
        base = y * w * 3
        rev = serpentine and (y & 1)
        for k in range(w):
            x = (w - 1 - k) if rev else k
            i = base + x * 3
            r = buf[i]; g = buf[i + 1]; b = buf[i + 2]
            if exact:
                best, bd = 0, 1e18
                for c in range(n_pal):
                    dr = r - pr[c]; dg = g - pg[c]; db = b - pb[c]
                    d = dr * dr + dg * dg + db * db
                    if d < bd:
                        bd = d; best = c
            else:
                best = int(lut_flat[(qidx(r, 0) * lv + qidx(g, 1)) * lv + qidx(b, 2)])
            out[y * w + x] = best
            er = (r - pal_w[best, 0]) * strength
            eg = (g - pal_w[best, 1]) * strength
            eb = (b - pal_w[best, 2]) * strength
            buf[i] = pal_w[best, 0]; buf[i + 1] = pal_w[best, 1]; buf[i + 2] = pal_w[best, 2]
            for dx, dy, wt in ker:
                sx = x - dx if rev else x + dx
                sy = y + dy
                if 0 <= sx < w and sy < h:
                    j = (sy * w + sx) * 3
                    v = buf[j] + er * wt
                    if clamp:
                        buf[j] = lo0 if v < lo0 else (hi0 if v > hi0 else v)
                    else:
                        buf[j] = v
                    v = buf[j + 1] + eg * wt
                    if clamp:
                        buf[j + 1] = lo1 if v < lo1 else (hi1 if v > hi1 else v)
                    else:
                        buf[j + 1] = v
                    v = buf[j + 2] + eb * wt
                    if clamp:
                        buf[j + 2] = lo2 if v < lo2 else (hi2 if v > hi2 else v)
                    else:
                        buf[j + 2] = v
    return out.reshape(h, w)


# ---------------------------------------------------------------- 分层量化

def _lut_two_tier(P6: np.ndarray, Pm: np.ndarray, lam: float,
                  space: str = "lab", levels: int = 64, theta: float | None = None):
    """对 levels³ 网格预计算"先用基础色还是中间色"。

    规则：网格点 c 上，基础色最近距离 d6、中间色最近距离 dm。
        d6² <= dm² + lam  → 用基础色（保持 6 色抖动，颗粒主动、平均准）
        否则               → 用中间色（把"对冲幅度"换成一个实色，颗粒直接消失）
    lam = 中间色必须比基础色近多少（ΔE²）才值得用；lam=0 等价于"最接近者胜"（≈64 色抖动），
    lam=∞ 等价于"只用 6 色"。取 √lam ≈ 3–6 即可做到"只在抖动最刺眼的地方掺中间色"。
    """
    pal = np.vstack([P6, Pm]).astype(np.float32)
    pal_w = pal if space == "rgb" else rgb_to_lab(pal)
    n6 = len(P6)
    rng = _SPACE_RANGE[space]
    axes = [np.linspace(lo, hi, levels, dtype=np.float32) for lo, hi in rng]
    grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    idx = np.empty(len(grid), dtype=np.uint8)
    step = 8192
    for s0 in range(0, len(grid), step):
        chunk = grid[s0:s0 + step]
        d6 = ((chunk[:, None, :] - pal_w[None, :n6, :]) ** 2).sum(2).min(1)
        if len(Pm):
            dm = ((chunk[:, None, :] - pal_w[None, n6:, :]) ** 2).sum(2).min(1)
        else:
            dm = np.full(len(chunk), np.inf, np.float32)
        if theta is not None:
            # 门槛式：6 色离得够近（ΔE<=theta）就用 6 色，否则允许掺中间色
            use6 = np.sqrt(d6) <= theta
        else:
            use6 = d6 <= dm + lam
        # 取该分支下的最近索引
        a6 = ((chunk[:, None, :] - pal_w[None, :n6, :]) ** 2).sum(2).argmin(1)
        if len(Pm):
            am = ((chunk[:, None, :] - pal_w[None, n6:, :]) ** 2).sum(2).argmin(1) + n6
        else:
            am = a6
        idx[s0:s0 + step] = np.where(use6, a6, am).astype(np.uint8)
    lut = idx.reshape(levels, levels, levels)
    scale = np.array([(levels - 1) / (hi - lo) for lo, hi in rng], np.float32)
    off = np.array([-lo * (levels - 1) / (hi - lo) for lo, hi in rng], np.float32)
    return lut, scale, off, pal


def dither_two_tier(rgb: np.ndarray, P6: np.ndarray, Pm: np.ndarray, lam: float = 9.0,
                    space: str = "lab", serpentine: bool = True, clamp: bool = True,
                    levels: int = 64, strength: float = 1.0, stats: dict | None = None,
                    theta: float | None = None) -> np.ndarray:
    """分层抖动：基础 6 色负责"范围拟合"，中间色只在抖动幅度大的地方顶上。

    theta 给定门槛（ΔE）：6 色最近距离 <= theta 时坚持用 6 色（颗粒主动但均值准），
    超过就允许用中间色（把大对冲换成小对冲，颗粒降下来）。
    """
    lut, _s, _o, pal = _lut_two_tier(P6, Pm, lam, space, levels, theta=theta)
    idx = dither_fs(rgb, pal, space=space, serpentine=serpentine, clamp=clamp,
                    strength=strength, levels=levels, lut=(lut, _s, _o))
    if stats is not None:
        u, c = np.unique(idx, return_counts=True)
        share = dict(zip(u.tolist(), (c / c.sum()).tolist()))
        n6 = len(P6)
        stats["base_share"] = sum(v for k, v in share.items() if k < n6)
        stats["inter_share"] = sum(v for k, v in share.items() if k >= n6)
        stats["n_inter_used"] = int(sum(1 for k in share if k >= n6))
    return idx


# ---------------------------------------------------------------- 有序抖动

def bayer(n: int = 8) -> np.ndarray:
    m = np.array([[0, 2], [3, 1]], dtype=np.int16)
    size = 2
    while size < n:
        m = np.block([[4 * m, 4 * m + 2], [4 * m + 3, 4 * m + 1]])
        size *= 2
    return (m + 0.5) / (size * size)


def blue_noise(n: int = 64, seed: int = 7) -> np.ndarray:
    """void-and-cluster 的近似实现：对随机序列按"稀疏处优先"重排。
    足够得到低频很弱的噪声掩模，用于 pairmix/有序抖动。"""
    rng = np.random.default_rng(seed)
    k = rng.random((n, n))
    # 迭代松弛：把过于聚集的点与空处交换
    yy, xx = np.mgrid[0:n, 0:n]
    for _ in range(6):
        # 用循环卷积算局部密度（高斯核，周期边界）
        krn = np.exp(-((yy - n // 2) ** 2 + (xx - n // 2) ** 2) / (2 * (n / 6.0) ** 2))
        krn = np.fft.ifftshift(krn)
        dens = np.real(np.fft.ifft2(np.fft.fft2(k) * np.fft.fft2(krn)))
        order = np.argsort(dens.ravel(), kind="stable")
        rank = np.empty(len(order), dtype=np.float32)
        rank[order] = np.arange(len(order))
        k = rank.reshape(n, n) / (n * n)
    return k


def dither_ordered(rgb: np.ndarray, pal: np.ndarray, space: str = "rgb",
                   phase: int = 0, levels: int = 64, mask: np.ndarray | None = None) -> np.ndarray:
    """Bayer 8x8 有序抖动：用阈值扰动缓冲区，再取最近色。"""
    h, w = rgb.shape[:2]
    pal_w = pal if space == "rgb" else rgb_to_lab(pal)
    src = rgb if space == "rgb" else rgb_to_lab(rgb)
    m = bayer(phase or 8)
    tile = np.tile(m, (h // m.shape[0] + 1, w // m.shape[1] + 1))[:h, :w]
    # 扰动幅度：调色板最近邻间距中位数的一半（足以在两个邻色之间来回，又不过噪）
    amp = float(np.median(_pal_spacing(pal_w))) * 0.5
    buf = src.astype(np.float32).copy() + ((tile - 0.5) * amp)[..., None]
    lo3 = np.array([lo for lo, _ in _SPACE_RANGE[space]], np.float32)
    hi3 = np.array([hi for _, hi in _SPACE_RANGE[space]], np.float32)
    idx = _nearest_exact(np.clip(buf, lo3, hi3), pal_w)
    return idx


# ---------------------------------------------------------------- 两点混合

def _pal_spacing(pal_w: np.ndarray) -> np.ndarray:
    d = ((pal_w[:, None, :] - pal_w[None, :, :]) ** 2).sum(2)
    np.fill_diagonal(d, np.inf)
    return np.sqrt(d.min(1))


def dither_pairmix(rgb: np.ndarray, pal: np.ndarray, space: str = "rgb",
                   knn: int = 6, mask: np.ndarray | None = None, seed: int = 7) -> np.ndarray:
    """对每个像素在 (k 个最近色里的任意两点) 中找"凸组合最接近目标"的一组，
    再按比例 t 用蓝噪声阈值决定取哪一点。这是"范围拟合"的显式实现：
    目标色永远被两个相邻调色板色的平均所表示，而不是被单个色块吸附。
    """
    h, w = rgb.shape[:2]
    pal_w = pal if space == "rgb" else rgb_to_lab(pal)
    src = (rgb if space == "rgb" else rgb_to_lab(rgb)).reshape(-1, 3).astype(np.float32)
    n = len(pal_w)
    if mask is None:
        mask = blue_noise(64, seed)
    mh, mw = mask.shape
    thr = np.tile(mask, (h // mh + 1, w // mw + 1))[:h, :w].reshape(-1)

    out = np.empty(len(src), dtype=np.uint8)
    step = 65536
    kk = min(knn, n)
    for s in range(0, len(src), step):
        px = src[s:s + step]
        d = ((px[:, None, :] - pal_w[None, :, :]) ** 2).sum(2)
        near = np.argpartition(d, kk - 1, axis=1)[:, :kk]        # (m, kk)
        pc = pal_w[near]                                          # (m, kk, 3)
        best_i = np.zeros(len(px), dtype=np.int16)
        best_j = np.zeros(len(px), dtype=np.int16)
        best_t = np.zeros(len(px), dtype=np.float32)
        best_e = np.full(len(px), np.inf, dtype=np.float32)
        for a in range(kk):
            for b in range(a + 1, kk):
                va = pc[:, a, :]
                vb = pc[:, b, :]
                seg = vb - va
                L2 = (seg ** 2).sum(1)
                ok = L2 > 1e-6
                t = np.clip(((px - va) * seg).sum(1) / np.where(ok, L2, 1.0), 0.0, 1.0)
                e = ((px - (va + seg * t[:, None])) ** 2).sum(1)
                e = np.where(ok, e, np.inf)
                m_ = e < best_e
                best_e = np.where(m_, e, best_e)
                best_i = np.where(m_, a, best_i)
                best_j = np.where(m_, b, best_j)
                best_t = np.where(m_, t, best_t)
        pick_j = thr[s:s + len(px)] < best_t
        out[s:s + len(px)] = np.where(pick_j, near[np.arange(len(px)), best_j],
                                      near[np.arange(len(px)), best_i])
    return out.reshape(h, w)


# ---------------------------------------------------------------- 指标

def _block_mean(x: np.ndarray, k: int) -> np.ndarray:
    h, w = x.shape[:2]
    h2, w2 = h // k * k, w // k * k
    a = x[:h2, :w2]
    if a.ndim == 2:
        return a.reshape(h2 // k, k, w2 // k, k).mean((1, 3))
    return a.reshape(h2 // k, k, w2 // k, k, 3).mean((1, 3))


def metrics(src_rgb: np.ndarray, out_rgb: np.ndarray, pal: np.ndarray,
            idx: np.ndarray | None = None) -> dict:
    """量化质量指标。全部在 Lab / CIE76（L 0..100）下计算。"""
    src = rgb_to_lab(src_rgb)
    out = rgb_to_lab(out_rgb)
    de = de76(src, out)
    res = {
        "de76_mean": float(de.mean()),
        "de76_p90": float(np.percentile(de, 90)),
        "de76_p99": float(np.percentile(de, 99)),
    }
    for k in (4, 8, 16, 32, 64):
        bm_s = _block_mean(src, k)
        bm_o = _block_mean(out, k)
        d = de76(bm_s, bm_o)
        res[f"block{k}_de76_mean"] = float(d.mean())
        res[f"block{k}_de76_p90"] = float(np.percentile(d, 90))
    # 平坦率：3x3 邻域完全同色（"色块"的直接度量）
    g = np.stack([out[..., 0], out[..., 1], out[..., 2]], -1)
    eq = np.ones(g.shape[:2], bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == dy == 0:
                continue
            sh = np.roll(np.roll(g, dy, 0), dx, 1)
            eq &= np.all(sh == g, axis=-1)
    res["flat3_frac"] = float(eq.mean())
    # 高频能量：图像减 3x3 均值（抖动颗粒的强弱）
    blur = cv2.blur(out, (3, 3))
    res["hf_energy"] = float(np.abs(out - blur).mean())
    if idx is not None:
        u, c = np.unique(idx, return_counts=True)
        p = c / c.sum()
        res["colors_used"] = int(len(u))
        res["color_entropy"] = float(-(p * np.log2(p)).sum())
        res["top1_share"] = float(p.max())
        # 8x8 块内的互异色数（纹理丰富度）
        h, w = idx.shape
        nb = (h // 8) * (w // 8)
        cnt = np.zeros(nb)
        for by in range(h // 8):
            sl = idx[by * 8:(by + 1) * 8]
            for bx in range(w // 8):
                cnt[by * (w // 8) + bx] = len(np.unique(sl[:, bx * 8:(bx + 1) * 8]))
        res["block8_colors_mean"] = float(cnt.mean())
    return res


def render(idx: np.ndarray, pal: np.ndarray) -> np.ndarray:
    return pal[idx.astype(int)].clip(0, 255).astype(np.uint8)


# ---------------------------------------------------------------- 几何

def load_fit(path: str | Path, w: int, h: int, rotate: int = 0, fit: str = "cover") -> np.ndarray:
    """与 host/e6_convert.py 一致的几何处理：先顺时针旋转，再按 fit 铺满。"""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    im = Image.open(path).convert("RGB")
    if rotate:
        im = im.rotate(-rotate, expand=True)          # 顺时针
    if fit == "cover":
        s = max(w / im.width, h / im.height)
        im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
        ox = (im.width - w) // 2
        oy = (im.height - h) // 2
        im = im.crop((ox, oy, ox + w, oy + h))
    else:
        im = im.resize((w, h), Image.LANCZOS)
    return np.asarray(im, dtype=np.float32)
