"""
13.3 英寸墨水屏电子相框外壳 —— 参数化模型（build123d）

硬件尺寸全部来自仓库内资料，不是猜的：
  * 屏 GDEP133C02：208.8 x 284.7 x 0.85 mm，可视区 202.8 x 270.4（docs/text/GDEP133C02_spec.txt）
  * 板 ESP32-133C02-IL：69.2 x 98.3 mm，60pin FPC 在上边，USB-C / microSD / 拨动开关在左边
  * 结构：前框（正面朝下打印，含屏槽+压边）+ 后盖（含主板柱、电池仓、挂墙孔）

坐标系：X = 宽（208.8 方向），Y = 高（284.7 方向），Z = 厚度，z=0 是相框正面。
所有尺寸单位 mm。改完参数直接重跑，STL/STEP 会落到 build/。

用法：
    .venv-cad/bin/python enclosure/frame.py            # 导出 STL + STEP
    .venv-cad/bin/python enclosure/frame.py --report   # 只打印体积/重量
"""
from __future__ import annotations

import argparse
from pathlib import Path

from build123d import (
    Box,
    Cylinder,
    Pos,
    RectangleRounded,
    Rot,
    export_step,
    export_stl,
    extrude,
)

# ----------------------------------------------------------------------------
# 1. 屏（改这里之前先看规格书第 4 页）
# ----------------------------------------------------------------------------
PAN_W, PAN_H, PAN_T = 208.8, 284.7, 0.85      # 屏外形
AA_W, AA_H = 202.8, 270.4                      # 可视区

WIN_MARGIN = 0.6        # 窗口比可视区每边放大多少（太小会露边，太大压边不够）
LIP = 1.6               # 屏前面的压边厚度（也就是第一层到屏面的距离）
POCKET_DEPTH = 1.4      # 屏后面留的深度：0.85 屏 + 0.3 胶带 + 0.25 FPC
POCKET_TOL = 0.30       # 屏槽单边间隙
POCKET_R = 1.5          # 屏槽圆角

# ----------------------------------------------------------------------------
# 2. 外框
# ----------------------------------------------------------------------------
BORDER = 11.0           # 外框边宽（要 ≥9 才放得下 Ø6.5 螺柱）
WALL = 2.4              # 侧壁厚
R_OUT = 5.0             # 外圆角
R_WIN = 2.5             # 窗口圆角
CAVITY_D = 11.0         # 内腔深度（z=3.0 ~ 14.0）
BACK_T = 2.4            # 后盖板厚
TONGUE_T = 1.8          # 后盖定位唇厚
TONGUE_H = 2.0          # 后盖定位唇高
TONGUE_TOL = 0.30       # 定位唇单边间隙

# ----------------------------------------------------------------------------
# 3. 主板（69.2 x 98.3，元件面朝屏）
# ----------------------------------------------------------------------------
PCB_W, PCB_H, PCB_T = 69.2, 98.3, 1.6
PCB_TOP_MARGIN = 8.0    # 板上边缘到屏上边缘的距离（给 FPC 折弯留位置）
PCB_FACE_Z = 9.5        # 板元件面（朝屏那一面）的 z，元件往 -Z 长
PCB_COMP_H = 3.5        # 板上最高元件（FPC 座 / USB-C）
PCB_CLEAR = 0.6         # 板四周余量
PCB_POST_R = 2.5
PCB_POST_X = (PCB_W / 2 - 4.0)
PCB_POST_Y = (PCB_H / 2 - 4.0)

# FPC 折弯包络：180° 折弯后占的厚度 = 屏背 + 2R + t
FPC_FOLD_R = 1.0        # 折弯半径，图纸要求 R≥0.5
FPC_T = 0.25            # FPC 厚度 0.15 + 加强片 0.1

# ----------------------------------------------------------------------------
# 4. 电池（软包，厚度别超过 8）
# ----------------------------------------------------------------------------
BAT_W, BAT_H, BAT_T = 62.0, 97.0, 8.0
BAT_Y = -95.0           # 电池仓中心 Y（往下放，压低重心）
BAT_TRAY_RECESS = 1.0   # 后盖上的下沉量
BAT_TRAY_WALL = 1.5
BAT_TRAY_H = 8.5        # 托盘挡墙高度（从下沉面朝屏方向）
BAT_SLACK = 0.5         # 电池仓单边余量

# ----------------------------------------------------------------------------
# 5. 五金
# ----------------------------------------------------------------------------
BOLT_PCD_INSET = BORDER / 2     # 螺柱中心距外沿
INSERT_D, INSERT_DEPTH = 4.2, 5.0      # M3 热熔铜螺母
SCREW_CB_D, SCREW_CB_DEPTH = 6.4, 1.3  # 后盖沉头
SCREW_HOLE_D = 3.4

KEYHOLE_X = 75.0        # 两个挂墙孔的中心距/2
KEYHOLE_Y = 125.0
KEYHOLE_PAD_W, KEYHOLE_PAD_H, KEYHOLE_PAD_T = 20.0, 18.0, 4.0
KEYHOLE_HOLE_D = 8.5    # 螺钉头入口
KEYHOLE_SLOT_W, KEYHOLE_SLOT_L = 4.2, 12.0

# 底部出线孔（USB-C 母座延长线从这里出去）
CABLE_SLOT_W, CABLE_SLOT_H, CABLE_SLOT_Z = 14.0, 7.0, 6.0
CABLE_SLOT_X = -30.0
VENT_D, VENT_N = 2.5, 3

# FPC 通道：屏的上边出排线，槽宽要够 60pin 排线自由折
FPC_SLOT_W = 46.0

# ----------------------------------------------------------------------------
# 派生尺寸
# ----------------------------------------------------------------------------
W = PAN_W + 2 * BORDER
H = PAN_H + 2 * BORDER
Z_CAV = LIP + POCKET_DEPTH + CAVITY_D          # 内腔到后盖内表面的 z
Z_TOP = Z_CAV + BACK_T                         # 整机总厚
WIN_W, WIN_H = AA_W + 2 * WIN_MARGIN, AA_H + 2 * WIN_MARGIN
POCKET_W, POCKET_H = PAN_W + 2 * POCKET_TOL, PAN_H + 2 * POCKET_TOL
PCB_CY = PAN_H / 2 - PCB_TOP_MARGIN - PCB_H / 2
PCB_POCKET_Z = PCB_FACE_Z + PCB_T              # 板背面 z
PANEL_BACK_Z = LIP + POCKET_DEPTH              # 屏背 z
FPC_FOLD_TOP = PANEL_BACK_Z + 2 * FPC_FOLD_R + FPC_T   # 折弯包络最深处
OUTLINE = RectangleRounded(W, H, R_OUT)


def bx(l: float, w: float, h: float, x: float = 0.0, y: float = 0.0, z: float = 0.0):
    """中心在 (x,y)、底面在 z 的长方体。"""
    return Pos(x, y, z + h / 2) * Box(l, w, h)


def rr_solid(w: float, h: float, r: float, z: float, t: float):
    return extrude(Pos(0, 0, z) * RectangleRounded(w, h, r), t)


def rr_ring(w: float, h: float, r: float, wall: float, z: float, t: float):
    return extrude(
        Pos(0, 0, z) * (RectangleRounded(w, h, r) - RectangleRounded(w - 2 * wall, h - 2 * wall, max(r - wall, 0.4))),
        t,
    )


# ----------------------------------------------------------------------------
# 前框
# ----------------------------------------------------------------------------
def build_front():
    part = rr_solid(W, H, R_OUT, 0, LIP + POCKET_DEPTH)              # 前板
    part -= rr_solid(WIN_W, WIN_H, R_WIN, 0, LIP + POCKET_DEPTH)     # 窗口打通
    part -= rr_solid(POCKET_W, POCKET_H, POCKET_R, LIP, POCKET_DEPTH)  # 屏槽
    part += rr_ring(W, H, R_OUT, WALL, LIP + POCKET_DEPTH, CAVITY_D)  # 侧壁

    # FPC 通道（屏上边）：把屏槽上侧的台阶挖开，让排线能翻到背面
    part -= bx(FPC_SLOT_W, BORDER + 2.0, POCKET_DEPTH + 0.02,
               0, PAN_H / 2 + POCKET_TOL, LIP)

    # 四角螺柱 + 热熔铜螺母孔
    boss_h = Z_CAV - (LIP + POCKET_DEPTH)
    for sx in (-1, 1):
        for sy in (-1, 1):
            cx, cy = sx * (W / 2 - BOLT_PCD_INSET), sy * (H / 2 - BOLT_PCD_INSET)
            part += Pos(cx, cy, LIP + POCKET_DEPTH + boss_h / 2) * Cylinder(3.25, boss_h)
            part -= Pos(cx, cy, Z_CAV - INSERT_DEPTH / 2) * Cylinder(INSERT_D / 2, INSERT_DEPTH)

    # 底部出线孔 + 通气孔
    part -= bx(CABLE_SLOT_W, WALL + 2, CABLE_SLOT_H, CABLE_SLOT_X, -H / 2 + WALL / 2, CABLE_SLOT_Z)
    for i in range(VENT_N):
        x = -90 + i * 20
        part -= Pos(x, -H / 2 + WALL / 2, 5.5) * Rot(90, 0, 0) * Cylinder(VENT_D / 2, WALL + 2)
    return part


# ----------------------------------------------------------------------------
# 后盖
# ----------------------------------------------------------------------------
def build_back():
    part = rr_solid(W, H, R_OUT, Z_CAV, BACK_T)
    # 定位唇：插进前框内腔，保证两个件对齐；四个角要让开前框的螺柱
    tongue = rr_ring(W - 2 * WALL - 2 * TONGUE_TOL, H - 2 * WALL - 2 * TONGUE_TOL,
                     R_OUT - WALL - TONGUE_TOL, TONGUE_T, Z_CAV - TONGUE_H, TONGUE_H)
    for sx in (-1, 1):
        for sy in (-1, 1):
            tongue -= bx(30, 30, TONGUE_H + 2, sx * (W / 2 - 15), sy * (H / 2 - 15),
                         Z_CAV - TONGUE_H - 1)
    part += tongue

    # 主板：4 根柱子 + 两条侧向导轨，板子元件面朝屏放上去
    post_h = Z_CAV - PCB_POCKET_Z
    for sx in (-1, 1):
        for sy in (-1, 1):
            part += Pos(sx * PCB_POST_X, PCB_CY + sy * PCB_POST_Y, PCB_POCKET_Z + post_h / 2) * Cylinder(
                PCB_POST_R, post_h)
    # 下边挡台：挂墙时板子不会往下滑
    part += bx(PCB_W + 2 * PCB_CLEAR, 1.2, Z_CAV - PCB_POCKET_Z, 0,
               PCB_CY - PCB_H / 2 - PCB_CLEAR / 2 - 0.6, PCB_POCKET_Z)

    # 电池仓：下沉槽 + 挡墙（左右墙开两道口，方便穿魔术贴）
    tray_w = BAT_W + 2 * (BAT_TRAY_WALL + BAT_SLACK)
    tray_h = BAT_H + 2 * (BAT_TRAY_WALL + BAT_SLACK)
    part -= bx(tray_w, tray_h, BAT_TRAY_RECESS, 0, BAT_Y, Z_CAV - BAT_TRAY_RECESS)
    part += Pos(0, BAT_Y, 0) * rr_ring(tray_w + 2.0, tray_h + 2.0, 3.5, BAT_TRAY_WALL + 1.0,
                                       Z_CAV - BAT_TRAY_RECESS - BAT_TRAY_H,
                                       BAT_TRAY_H + BAT_TRAY_RECESS)
    for sy in (-1, 1):
        y = BAT_Y + sy * BAT_H / 2
        part -= bx(tray_w + 2, 6, BAT_TRAY_H + 1, 0, y,
                   Z_CAV - BAT_TRAY_RECESS - BAT_TRAY_H - 0.5)

    # 挂墙孔：内侧加厚垫 + 葫芦孔（下圆上槽）
    kh_z0 = Z_CAV - KEYHOLE_PAD_T
    kh_h = KEYHOLE_PAD_T + BACK_T + 1.0
    for sx in (-1, 1):
        cx = sx * KEYHOLE_X
        part += bx(KEYHOLE_PAD_W, KEYHOLE_PAD_H, KEYHOLE_PAD_T, cx, KEYHOLE_Y, kh_z0)
        part -= Pos(cx, KEYHOLE_Y - KEYHOLE_SLOT_L / 2, kh_z0 + kh_h / 2) * Cylinder(KEYHOLE_HOLE_D / 2, kh_h)
        part -= bx(KEYHOLE_SLOT_W, KEYHOLE_SLOT_L, kh_h, cx, KEYHOLE_Y, kh_z0)

    # 螺钉孔 + 沉头
    for sx in (-1, 1):
        for sy in (-1, 1):
            cx, cy = sx * (W / 2 - BOLT_PCD_INSET), sy * (H / 2 - BOLT_PCD_INSET)
            part -= Pos(cx, cy, Z_CAV + BACK_T / 2) * Cylinder(SCREW_HOLE_D / 2, BACK_T + 2)
            part -= Pos(cx, cy, Z_TOP - SCREW_CB_DEPTH / 2) * Cylinder(SCREW_CB_D / 2, SCREW_CB_DEPTH + 0.1)
    return part


# ----------------------------------------------------------------------------
# 硬件占位体（用于干涉检查与预览）
# ----------------------------------------------------------------------------
def hardware_proxies():
    panel = Pos(0, 0, LIP + 0.15 + PAN_T / 2) * Box(PAN_W, PAN_H, PAN_T)
    board = Pos(0, PCB_CY, PCB_FACE_Z + PCB_T / 2) * Box(PCB_W, PCB_H, PCB_T)
    conn = Pos(0, PCB_CY + PCB_H / 2 - 8, PCB_FACE_Z - PCB_COMP_H / 2) * Box(30, 6, PCB_COMP_H)
    batt = Pos(0, BAT_Y, Z_CAV - BAT_TRAY_RECESS - BAT_T / 2) * Box(BAT_W, BAT_H, BAT_T)
    return {"panel": panel, "pcb": board + conn, "battery": batt}


# ----------------------------------------------------------------------------
# 自检：间隙与干涉
# ----------------------------------------------------------------------------
def fpc_envelope():
    """折弯包络的保守方盒：屏上边往外 10 mm、屏背到 2R+t、宽度按 60pin 座 30 mm。"""
    depth = 2 * FPC_FOLD_R + 2.0          # 折弯在 Y 方向只占 2R 多一点
    return bx(30, depth, FPC_FOLD_TOP - PANEL_BACK_Z,
              0, PAN_H / 2 + depth / 2, PANEL_BACK_Z)


def check(front, back):
    hw = hardware_proxies()
    fold = fpc_envelope()
    if FPC_FOLD_TOP > PCB_FACE_Z - PCB_COMP_H:
        print(f"  [干涉] 排线包络 {FPC_FOLD_TOP:.2f} 超过主板元件起始 {PCB_FACE_Z - PCB_COMP_H:.2f}")
        return False
    pairs = [
        ("前框 x 后盖", front, back),
        ("屏 x 前框", hw["panel"], front),
        ("屏 x 后盖", hw["panel"], back),
        ("主板 x 前框", hw["pcb"], front),
        ("主板 x 后盖", hw["pcb"], back),
        ("电池 x 前框", hw["battery"], front),
        ("电池 x 后盖", hw["battery"], back),
        ("排线包络 x 前框", fold, front),
        ("排线包络 x 后盖", fold, back),
        ("排线包络 x 主板", fold, hw["pcb"]),
    ]
    ok = True
    for name, p in (("前框", front), ("后盖", back)):
        n = len(p.solids())
        print(f"  [{'OK ' if n == 1 else '散件'}] {name}: {n} 个实体")
        ok &= n == 1
    for name, a, b in pairs:
        v = (a & b).volume
        flag = "OK " if v < 1.0 else "干涉"
        ok &= v < 1.0
        print(f"  [{flag}] {name}: 重叠 {v:.2f} mm3")
    return ok


def report(front, back):
    vol_f, vol_b = front.volume, back.volume
    print(f"外框尺寸      {W:.1f} x {H:.1f} x {Z_TOP:.1f} mm")
    print(f"窗口          {WIN_W:.1f} x {WIN_H:.1f} mm（压边 侧 {(PAN_W - WIN_W) / 2:.2f} / 上下 {(PAN_H - WIN_H) / 2:.2f}）")
    print(f"屏槽          {POCKET_W:.1f} x {POCKET_H:.1f} x {POCKET_DEPTH:.2f} mm")
    print(f"内腔深        {CAVITY_D:.1f} mm（屏背 z=3.0，后盖内表面 z={Z_CAV:.1f}）")
    print(f"板元件面 z    {PCB_FACE_Z:.1f}，元件顶到屏背 {PCB_FACE_Z - PCB_COMP_H - PANEL_BACK_Z:.1f} mm")
    print(f"排线折弯包络  z {PANEL_BACK_Z:.2f}..{FPC_FOLD_TOP:.2f}（R={FPC_FOLD_R}, t={FPC_T}）"
          f" → 到元件余量 {PCB_FACE_Z - PCB_COMP_H - FPC_FOLD_TOP:.2f} mm")
    print(f"PCB_FACE_Z 可用范围 {FPC_FOLD_TOP + PCB_COMP_H:.2f} .. {Z_CAV - PCB_T - 1.0:.2f}")
    print(f"电池仓        {BAT_W:.0f} x {BAT_H:.0f} x {BAT_T:.0f}，到屏背余量 {Z_CAV - BAT_TRAY_RECESS - BAT_T - (LIP + POCKET_DEPTH):.1f} mm")
    print(f"前框体积      {vol_f / 1000:.1f} cm3  ≈ {vol_f / 1000 * 1.24:.0f} g (PLA 1.24)")
    print(f"后盖体积      {vol_b / 1000:.1f} cm3  ≈ {vol_b / 1000 * 1.24:.0f} g (PLA 1.24)")
    print(f"整机塑料重    ≈ {(vol_f + vol_b) / 1000 * 1.24:.0f} g")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true", help="只打印自检信息，不导出")
    ap.add_argument("--out", default=str(Path(__file__).parent / "build"))
    args = ap.parse_args()

    front, back = build_front(), build_back()
    report(front, back)
    if not check(front, back):
        raise SystemExit("干涉检查未通过，先改参数再导出")
    if args.report:
        return

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    # STL 直接给到打印姿态：前框正面朝下、后盖背面朝下，切片器里不用再翻面
    back_print = Pos(0, 0, Z_TOP) * Rot(180, 0, 0) * back
    export_stl(front, str(out / "frame_front.stl"), tolerance=0.12, angular_tolerance=0.25)
    export_stl(back_print, str(out / "frame_back.stl"), tolerance=0.12, angular_tolerance=0.25)
    export_step(front, str(out / "frame_front.step"))
    export_step(back, str(out / "frame_back.step"))
    print(f"\n导出到 {out}")


if __name__ == "__main__":
    main()
