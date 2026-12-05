#!/usr/bin/env python3
"""把 tools/make_edit_table.py 里所有 preset 反解成可读的轨迹字典。

用法： ./.venv/bin/python tools/dump_waveform_library.py -o notes/waveform/waveform-library.md
"""
from __future__ import annotations
import argparse, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                ".cache-cad/ref/epaper-lut-research/tools"))
from epdlut import s6, lint
import importlib.util, inspect

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("met", os.path.join(HERE, "make_edit_table.py"))
met = importlib.util.module_from_spec(spec); spec.loader.exec_module(met)

def build(preset_name):
    """复刻 make_edit_table.main 的构建逻辑，返回 (bytes, labels)"""
    t = s6.blank_table()
    preset = met.PRESETS[preset_name]
    if preset_name == "long2":
        for k, sp in preset.items():
            if sp[0] == "plain":
                s6.set_block(t, k, s6.pack(sp[1]) if sp[1] else [])
            else:
                _, pre, m, group, tail = sp
                rows = s6.pack(pre) if pre else []
                ph = [s6.Phase(lv, n) for lv, n in group] + [s6.Phase("", 0)] * (6 - len(group))
                rows = rows + [s6.Row(m, 1, 0, ph)]
                if tail: rows = rows + s6.pack(tail)
                s6.set_block(t, k, rows)
    elif preset_name == "freq":
        sp = {1:(1,1),2:(1,1),3:(2,2),4:(2,2),5:(4,4),6:(4,4),7:(8,8)}
        for k, m in preset.items():
            if not m: s6.set_block(t, k, []); continue
            n,_ = sp[k]; ends_k = k % 2 == 1
            a = s6.Phase("S" if ends_k else "K", n); b = s6.Phase("K" if ends_k else "S", n)
            s6.set_block(t, k, [s6.Row(m,1,0,[a,b,s6.Phase("",0),s6.Phase("",0),s6.Phase("",0),s6.Phase("",0)])])
    else:
        for k, segs in preset.items():
            s6.set_block(t, k, s6.pack(segs) if segs else [])
    return s6.finalize(t)

def labels_of(name):
    if name in met.LABELS: return met.LABELS[name]
    return met.LABELS_EXTRA.get(name, [""]*8)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("-o","--out",required=True)
    a = ap.parse_args()
    lines = ["# 波形轨迹库（从 make_edit_table.py 的 preset 反解）","",
             "> 自动生成。每行 = 一条槽轨迹（码 0-7），格式 `[电平×帧数, ...]`。",
             "> 电荷闸门用面板实际 PWR `0F 00 28 2C 28 38` 校验。",""]
    for name in sorted(met.PRESETS):
        try: e = build(name)
        except Exception as ex:
            lines.append(f"## `{name}` — 构建失败：{ex}\n"); continue
        d = s6.decode_table(e)
        r = lint.lint_s6(e, panel="7.09", pwr="0F 00 28 2C 28 38", pll=0x08, cdi=0xF7,
                         codes=[1,2,3,4,5,6,7])
        labs = labels_of(name)
        lines.append(f"## `{name}`")
        lines.append(f"刷新 {d.refresh_frames()} 帧 ｜ lint {'PASS' if r['pass'] else 'FAIL'} ｜ 说明：{', '.join(sorted(set(labs)))[:120]}")
        lines.append("")
        lines.append("| 码 | 名称 | 轨迹 | 帧数 |")
        lines.append("|---|---|---|---|")
        for k in range(8):
            segs = s6.segments(e, k)
            txt = " ".join(f"{lv or '0'}×{n}" for lv, n in segs) if segs else "（空 = 保持）"
            if len(txt) > 90: txt = txt[:87] + "…"
            lines.append(f"| {k} | {labs[k] if k < len(labs) else ''} | {txt} | {d.block_frames()[k]} |")
        lines.append("")
    open(a.out,"w").write("\n".join(lines)+"\n")
    print(f"[ok] {a.out}: {len(met.PRESETS)} 个 preset")

if __name__ == "__main__":
    raise SystemExit(main())
