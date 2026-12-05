# cards/ 索引

色卡规格与实验数据。三种角色，别混：

## 1. 现行

| 文件 | 内容 | 状态 |
|---|---|---|
| `P64C.json` | **定稿的 64 色卡**：8×8 格，每格 `prior + seg + code`，23 段 | 现行，固件 `card_data.c` 由它生成 |
| `tables/bluew2.bin`、`tables/mono1.bin` | 两张 800 B 波形表（8 槽），卡规格引用的编辑遍 | 现行 |

色板的实测数据在 `out/probe/CP64C/cells.json`（屏上每格中位 RGB），
选色与评估见 [../notes/dither-6c-vs-64c-2026-12-05.md](../notes/dither/dither-6c-vs-64c-2026-12-05.md)。

## 2. 候选池（选色的数据来源，不是待刷的卡）

| 文件 | 内容 |
|---|---|
| `A1.json` / `A2.json` | 两张 256 格卡：同一批 176 个配方按"色相排列"/"按段排列"两种版面。`A2` 的实测色是选色用的基准（`out/probe/CA2/cells.json`） |
| `provenance.json` | A1 每格的代表色、来源照片、配方、是否近似 |
| `report.md` | A 套规格报告：2512 个样本 → 248 个代表色 → 176 个不同配方 |

> 注意：A1 与 A2 对**同一个配方**的实测差异中位 12.7 ΔE，两套数据不能混用；
> 只有 A2 与 `CP64C` 复测自洽（中位 2.8 ΔE）。详见上面那篇笔记的 §8.3。

## 3. 历史（`archive/`）

| 文件 | 内容 | 为什么归档 |
|---|---|---|
| `archive/P64.json`、`archive/P64B.json` | 64 色卡的早期两版 | 被 P64C 取代（间距从 1.73 → 3.18 ΔE） |
| `archive/B1*.json`、`archive/B2*.json` | 第一批实验卡（4 先验 × 码组合） | 被 A/A2 候选池取代 |
| `archive/test.json` | 最早的一张测试卡 | 一次性验证用 |

对应说明保留在 `README-B.md`（B 套）与 `report.md`（A 套）。

## 生成与刷新

```bash
# 由卡规格生成固件用的 card_data.c（表 + 分段 + 像素平面）
./.venv/bin/python tools/gen_card.py cards/P64C.json

# 生成版面图（打印/核对用）
./.venv/bin/python tools/gen_layout.py
```

刷卡的固件是 `firmware/lut_probe/`：按像素索引分段刷新，色卡与图像两种模式。
