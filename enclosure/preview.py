"""
生成预览图（SVG）：爆炸图 / 顶部侧剖 / 底部侧剖 / 后盖内侧。
    XDG_CACHE_HOME=$PWD/.cache-cad .venv-cad/bin/python enclosure/preview.py
再由 enclosure/render.sh 用 Chromium 把 sheet.html 截成 sheet.png。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from build123d import Box, ExportSVG, Plane, Pos, section

import frame as F

OUT = Path(__file__).parent / "build" / "preview"
OUT.mkdir(parents=True, exist_ok=True)

GRAY = (0.72, 0.72, 0.72)
GREEN = (0.04, 0.55, 0.33)
ORANGE = (0.80, 0.45, 0.05)
BLUE = (0.05, 0.23, 0.60)
BLACK = (0.08, 0.08, 0.08)


def sheet(parts, origin, up, path: Path, scale: float):
    svg = ExportSVG(scale=scale)
    for name, (_, color) in parts.items():
        svg.add_layer(name, line_color=color, line_weight=0.5)
    for name, (shape, _) in parts.items():
        visible, _hidden = shape.project_to_viewport(origin, viewport_up=up)
        svg.add_shape(visible, layer=name)
    svg.write(str(path))
    print("wrote", path.name)


def _band(shape, y0: float, y1: float):
    """只保留 y0..y1 区段。"""
    bb = shape.bounding_box()
    if bb.max.Y < y0 or bb.min.Y > y1:
        return None
    big = Box(F.W * 6, F.H * 6, 400)
    return shape - Pos(0, y0 - F.H * 3, 0) * big - Pos(0, y1 + F.H * 3, 0) * big


def _face(shape, y0: float, y1: float):
    """取 x=0 处的剖面（闭合面），用于画分层剖面图。"""
    if shape is None:
        return None
    band = _band(shape, y0, y1)
    if band is None:
        return None
    sk = section(band, Plane.YZ)
    return sk if sk.area > 0.01 else None


def thickness_chart(path: Path):
    """手绘厚度分配图：z 轴 0..16.4，每件一行，标出厚度。"""
    import frame as F
    k = 40.0
    x0, top, h, gap = 120.0, 78.0, 28.0, 13.0
    rows = [
        ("前框", [(0.0, F.LIP), (F.LIP, F.LIP + F.POCKET_DEPTH)], "压边 1.6 ｜ 屏槽 1.4", "#111111"),
        ("屏", [(F.LIP + 0.15, F.LIP + 0.15 + F.PAN_T)], "0.85", "#9e9e9e"),
        ("主板", [(F.PCB_FACE_Z - F.PCB_COMP_H, F.PCB_FACE_Z), (F.PCB_FACE_Z, F.PCB_FACE_Z + F.PCB_T)],
         "元件最高 3.5 ｜ PCB 1.6", "#0a8c54"),
        ("电池", [(F.Z_CAV - F.BAT_TRAY_RECESS - F.BAT_T, F.Z_CAV - F.BAT_TRAY_RECESS)], "软包 8.0", "#cc730d"),
        ("后盖", [(F.Z_CAV - F.TONGUE_H, F.Z_CAV), (F.Z_CAV, F.Z_TOP)], "定位唇 2.0 ｜ 板 2.4", "#0a3b99"),
    ]
    width = x0 + F.Z_TOP * k + 210
    height = top + len(rows) * (h + gap) + 64
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" '
         f'viewBox="0 0 {width:.0f} {height:.0f}">'
         '<style>text{font-family:"PingFang SC",sans-serif}'
         '.lb{font-size:13px;fill:#333}.sm{font-size:12px;fill:#555}'
         '.ax{font-size:11px;fill:#888}.dot{stroke:#c8c8c8;stroke-dasharray:4 4;stroke-width:1}</style>']
    y_axis = height - 34
    for z, note in ((F.LIP + F.POCKET_DEPTH, "屏背 3.0"), (F.Z_CAV, "后盖内表面 14.0")):
        x = x0 + z * k
        o.append(f'<line class="dot" x1="{x:.1f}" y1="{top - 26:.0f}" x2="{x:.1f}" y2="{y_axis}"/>')
        o.append(f'<text class="ax" x="{x:.1f}" y="{top - 32:.0f}" text-anchor="middle">{note}</text>')
    o.append(f'<line x1="{x0}" y1="{y_axis}" x2="{x0 + F.Z_TOP * k:.1f}" y2="{y_axis}" stroke="#aaa"/>')
    for z in range(0, 17, 2):
        x = x0 + z * k
        o.append(f'<line x1="{x:.1f}" y1="{y_axis - 4}" x2="{x:.1f}" y2="{y_axis + 4}" stroke="#aaa"/>')
        o.append(f'<text class="ax" x="{x:.1f}" y="{y_axis + 18}" text-anchor="middle">{z}</text>')
    o.append(f'<text class="ax" x="{x0 + F.Z_TOP * k + 26:.0f}" y="{y_axis + 18}">z / mm</text>')
    for i, (name, bars, text, color) in enumerate(rows):
        y = top + i * (h + gap)
        z_lo, z_hi = bars[0][0], bars[-1][1]
        o.append(f'<text class="lb" x="18" y="{y + h / 2 + 5:.0f}">{name}</text>')
        o.append(f'<rect x="{x0 + z_lo * k:.1f}" y="{y:.0f}" width="{(z_hi - z_lo) * k:.1f}" '
                 f'height="{h}" rx="3" fill="{color}" fill-opacity="0.18" stroke="{color}" stroke-width="1.4"/>')
        for (za, zb), _ in zip(bars[1:], bars[1:]):
            pass
        for za, zb in bars[1:]:
            x = x0 + za * k
            o.append(f'<line x1="{x:.1f}" y1="{y:.0f}" x2="{x:.1f}" y2="{y + h:.0f}" '
                     f'stroke="{color}" stroke-width="1.2" stroke-dasharray="3 3"/>')
        o.append(f'<text class="sm" x="{x0 + z_hi * k + 10:.1f}" y="{y + h / 2 + 4:.0f}">{text}</text>')
    o.append("</svg>")
    path.write_text("\n".join(o))
    print("wrote", path.name)


def back_view(path: Path):
    sheet({"back": (F.build_back(), BLACK)}, (0, 0, -1600), (0, 1, 0), path, 0.62)


if __name__ == "__main__":
    hw = F.hardware_proxies()
    parts = [
        ("front", F.build_front(), BLACK),
        ("panel", hw["panel"], GRAY),
        ("pcb", hw["pcb"], GREEN),
        ("battery", hw["battery"], ORANGE),
        ("back", F.build_back(), BLUE),
    ]
    thickness_chart(OUT / "thickness.svg")
    sheet({"front": (F.build_front(), BLACK), "back": (Pos(0, 0, 900) * F.build_back(), BLUE)},
          (-1600, -2100, -1500), (0, 0, 1), OUT / "iso.svg", 0.42)
    back_view(OUT / "back.svg")
