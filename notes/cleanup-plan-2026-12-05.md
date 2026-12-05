# 整理计划（2026-12-05）

> 范围：12-03 ～ 12-05 这三天原生多色 / 64 色抖动探索留下的文档、脚本、实验产物。
> 本文只做**清点与方案**，所有删除/移动都列在 B、C 两档，执行前需要你点头。

---

## 0. 三句话结论

1. **最紧急的不是清理，是提交。** 两天的产出（13 篇笔记、19 个工具、`cards/`、`firmware/lut_probe/`、
   `enclosure/`、`epd_server` 的 `power_mgr`）**全部未入库**，只存在于工作区；最近一次提交是 **11-07**。
2. **体积问题集中在 `out/`（348 MB）和三个构建目录（253 MB）**，其中约 **300 MB 是可再生成的中间件**，
   真正有信息量的（`cells.json`、`metrics.json`、结论图）不到 20 MB。
3. **文档不缺，缺索引和"作废标记"**：28 篇笔记里已有 7 处引用指向已删文件，README 的目录/结论有几条已经过时。

---

## 1. 现状数字（实测）

| 目录 | 体积 | 文件数 | 状态 |
|---|---:|---:|---|
| `.venv-cad` | 634 MB | — | CAD 专用环境（只服务 `enclosure/`） |
| `out/` | 348 MB | 437 | 实验产物，`gitignore` |
| `firmware/` | 158 MB | — | 其中 `lut_probe/build` 148 MB |
| `.venv` | 130 MB | — | Python 环境，`gitignore` |
| `docs/` | 114 MB | — | 厂家资料 + 两个 demo zip（`gitignore` 已排除 pdf/zip） |
| `host/` | 90 MB | — | 其中 `EDPHost/.build` 75 MB |
| `images/` | 78 MB | 12 | 个人照片，`gitignore` |
| `enclosure/` | 30 MB | — | 其中 `build/` 30 MB |
| `backups/` | 27 MB | — | 出厂固件 16 MB + 3 份 SD 镜像（各 3.7 MB） |
| `.cache-cad` | 22 MB | — | 外部参考仓库克隆，**被 5 个制卡脚本导入，不能删** |
| `vendor/` | 17 MB | — | 厂家示例源码 |
| `cards/` | 248 KB | 16 | 卡规格，**未入库** |
| `notes/` | 344 KB | 28 | 27 篇笔记 + archive 1 篇，**14 篇未入库**（含本计划） |
| `tools/` | 332 KB | 29 | 22 个 .py + 7 个 .sh，**19 个未入库** |

`out/` 内部：

| 子目录 | 体积 | 内容 | 可再生成？ |
|---|---:|---|---|
| `out/probe/` | 140 MB | 101 目录：48 张面板照片(jpg 7.9 MB) + 48 份 `cells.json`(0.8 MB) + **96 张 `normalized.png`/`overlay.png`(131 MB)** | **是**（`panel_capture.py` 从 jpg 重跑） |
| `out/calib/` | 153 MB | 色板 json + 7 个 `cmp*` 对照目录(123 MB) + 预览图 | 部分（`.idx.npy` 是缓存） |
| `out/verify/` | 34 MB | Swift 上位机截图历史 | 否（但已无用） |
| `out/` 顶层 | ~14 MB | `*.bin` / `*_image.h` / `*_frame0.png` / 日志 | 是 |

其中 **38 个 `*.idx.npy` 共 70 MB**，纯粹是抖动结果的缓存。

---

## 2. 五类问题（按风险排序）

### P0 · 未提交（风险最高）

```
未跟踪：cards/  enclosure/  firmware/lut_probe/  firmware/epd_server/main/power_mgr.{c,h}
        notes/*.md ×14  tools/*.py ×19
已修改未提交：README.md  .gitignore  firmware/epd_server/*（17 个文件）
```
一次误操作（清工作区、`git checkout .`）就会丢掉三天的工作。

### P1 · 中间件占着地方

`out/probe` 的 96 张 `normalized.png`/`overlay.png`（131 MB）只是透视校正的中间图，
原照片和 `cells.json` 都在，随时可重跑；38 个 `.idx.npy`（70 MB）是抖动缓存；
三个 `build/`（253 MB）是编译产物。

### P2 · 重复与取代关系没有标记

- `out/calib/` 有 **7 个 `cmp*` 目录**，其中 `cmp` / `cmp_DSCF1226` / `cmp_DSCF7989` / `cmp6901` / `cmp7989`
  是同一批实验的不同命名（我这两天跑出来的），互相重复。
- `cards/` 里 `P64.json`、`P64B.json` 已被 `P64C.json` 取代；`B1/B2` 是第一批卡（历史）；`A1/A2` 是候选池来源（要留）。
- `out/calib/dscf1226_p64*.png`、`ppt02_p64*.png` 是色域映射之前的版本，结论已被推翻。
- `tools/make_chart.py` vs `make_chart3.py`、`analyze_matrix.py` 已被 `panel_capture.py` 取代。

### P3 · 文档索引缺失 / 有过时结论

- `notes/` 27 篇没有索引；`README.md` 的「目录」列的是 11 月的结构，没有 `cards/`、`firmware/lut_probe/`、
  `tools/dither.py` 这一批。
- `README.md`「关键结论」里这条**已被推翻**：
  「抖动要对着面板实测色算误差（红 160,32,32…）」——实测证明 6 个名义色并不是屏上色，
  现在的做法是「64 个实测色 + 色域映射」，见 `notes/dither/dither-6c-vs-64c-2026-12-05.md`。
- 7 处引用指向已删文件（`out/probe/serial*.log`、`out/probe/matrix_map.png`、`out/bench.log` 等）。

### P4 · 工具职责重叠、命名不统一

29 个脚本混在一起：出图（`e6_convert`、`dither`、`cmp_dither`、`render_native`）、
采集（`panel_capture`、`serial_capture`、`probe_parse`）、制卡（`gen_card`、`make_chart*`、`make_edit_table`）、
构建（`flash.sh`、`env.sh`、`epd-server.sh`）。没有一份说明谁现行、谁作废。

---

> **C 档执行记录（12-05）**
> - C1 已提交并推送：4 个 commit（笔记+工具 / 色卡+探针固件 / epd_server 休眠 / 外壳）。
> - C2 已归档：`cards/archive/` 收 7 个被取代的卡，新增 `cards/README.md` 索引。
> - C3 已执行：`notes/` 拆成 platform / waveform / native-color / dither，新增 `notes/README.md`，
>   44 处路径引用已同步，38 条 md 链接 0 死链。
> - C4 已执行：删除 `.venv-cad`（634 MB）；`.cache-cad` 保留（是依赖，不是缓存）。
> - C5 决定：`images/` 留在仓库（已 gitignore）。

## 3. 目标结构

```
cards/
  A1.json A2.json provenance.json tables/      ← 候选池来源，留
  P64C.json                                    ← 现行 64 色板
  archive/  P64.json P64B.json B1* B2* test.json  ← 被取代/历史
  README.md                                    ← 现有 report.md + README-B.md 合并

notes/
  README.md                                    ← 索引：主题分组的表格（27 篇，一行摘要 + 状态）
  （文件保持平铺，不建子目录 —— 已有 25 处交叉链接，移动成本不值）

tools/
  README.md                                    ← 索引：用途 / 输入输出 / 现行或被取代
  （同样保持平铺）

out/                                           ← 只当"临时区"，不留结论
  <date>-<topic>/                              ← 每轮实验一个目录：1–2 张结论图 + metrics.json
  _tmp/                                        ← 中间件，随时可清
```

---

## 4. 动作清单

### A 档 · 零风险，随时可以做（约 1 小时）

| # | 动作 | 产出 |
|---|---|---|
| A1 | 建 `notes/README.md`：27 篇按"平台/波形/原生多色/抖动/工程"分组，每篇一行摘要 + 状态（现行 / 被取代 / 历史） | 一份能一眼找到东西的索引 |
| A2 | 建 `tools/README.md`：29 个脚本的用途、输入输出、是否现行；标注 `make_chart3` / `analyze_matrix` 已被取代 | 同上 |
| A3 | 更新 `README.md`：目录补 `cards/`、`firmware/lut_probe/`、`out/` 约定；改掉过时的"用名义色算误差"结论 | 入口文档与现状一致 |
| A4 | 修引用：实际只有 4 处是「声称文件存在」（`serial*.log`、`matrix_cells.json`、`matrix_map.png`），另外 3 处是命令示例、本身会生成文件；已在笔记里标「已随 12-03 清理删除」 | 文档不再指向空气 |
| A5 | 把本文与 `notes/*-2026-12-0{3,4,5}.md` 互相加"相关"链接 | 三天的记录串成一条线 |

### B 档 · 删除（可再生成 / 已无用），**需要你确认**

| # | 对象 | 释放 | 可逆性 |
|---|---|---:|---|
| B1 | `out/probe/*/normalized.png` + `overlay.png`（96 张） | **131 MB** | 可逆：`panel_capture.py` 用原照片重跑 |
| B2 | `out/**/*.idx.npy`（38 个抖动缓存） | **70 MB** | 可逆：重跑 30 s/个 |
| B3 | `out/calib/cmp*` 收成 1 个目录（保留 `metrics.json` + 最终变体 PNG）；删掉 6 个重复目录 | **~110 MB** | 半可逆：图能重生成 |
| B4 | `firmware/lut_probe/build`、`host/EDPHost/.build`、`enclosure/build` | **253 MB** | 可逆：`idf.py build` / `swift build` |
| B5 | `out/verify/*`（Swift 截图历史，34 MB）、`out/genshin01_image.h`（5.7 MB，无任何引用）、`out/*_frame0.png` 中未被笔记引用的 | **~42 MB** | 截图不可再生，但已无用 |
| B6 | `backups/sdcard-20261106-200925`、`-201043` 两份旧 SD 镜像（留最新 `-202608`） | **7.4 MB** | 否（但内容已被最新一份覆盖） |

合计约 **610 MB**，且真正不可再生的只有 B5 的截图和 B6 的旧镜像。

> 注意：B1/B3 执行前要先跑一遍"笔记引用检查"（见第 6 节），把被笔记点名的文件排除在外。

### C 档 · 需要你拍板

| # | 问题 | 我的建议 |
|---|---|---|
| C1 | **两天的工作怎么提交？** | 拆 3 个 commit：① `notes/` 14 篇 + README 更新 ② `tools/` 19 个脚本 + tools/README ③ `cards/` + `firmware/lut_probe/` + `epd_server` 的 power_mgr。历史更清楚，也方便回退 |
| C2 | `cards/` 里的历史卡（P64/P64B/B1/B2/test）怎么办 | 移到 `cards/archive/`，`P64C` 留在顶层当现行 |
| C3 | `notes/` 要不要按主题分目录 | **建议不分**：25 处交叉链接，收益不抵成本；用 A1 的索引代替 |
| C4 | `.venv-cad` 634 MB 留不留 | **已执行（12-05）**：删除；重建命令写进 `enclosure/README.md` §8 |
| C5 | `images/` 78 MB 个人照片 | 已 gitignore；若嫌仓库占地方，可移到仓库外的 `~/Pictures/epd-test/`，笔记里改路径 |

---

## 5. 执行顺序

```
第 1 步（保命）      C1 提交  →  git status 干净，两天的东西进历史
第 2 步（可读性）    A1 A2 A3 A4 A5  →  README + 两份索引 + 死链清零
第 3 步（腾地方）    B4 B2 B1 B3 B5 B6  →  逐项确认后执行，先构建目录（最安全）再到 out/
第 4 步（收尾）      C2 归档 cards/  →  顶层只留现行
```

每步之后我都跑一次自检：`git status`、`du -sh`、以及"笔记里所有 `out/...` 引用是否存在"。

---

## 6. 往后要守的三条

1. **每轮实验只留三样东西**：一张结论图、一份 `metrics.json`、一段笔记。
   中间件（`.idx.npy`、`normalized.png`、临时 bin）一律进 `out/_tmp/`，随时可删。
2. **笔记命名**：实验记录带日期 `<主题>-<日期>.md`；概念性文档不带日期（如 `s6-waveform-format.md`）。
   被推翻的笔记**不删**，在开头加一行"→ 已由 xxx 取代"。
3. **`out/` 每两周清一次**：本文的 B1/B2 那两条命令固定下来，作为常规动作。

---

## 7. 自检清单（执行时用）

```bash
# 1) 提交完整性
git status --porcelain          # 期望：只剩 B 档要删的（都在 .gitignore 里，应为空）

# 2) 笔记引用是否都指向存在的文件
grep -ho 'out/[A-Za-z0-9_/.-]*\.[a-z]*' notes/*.md | sort -u | while read f; do
  [ -e "$f" ] || echo "死链: $f"; done

# 3) 体积复核
du -sh out/ firmware/ host/ .venv-cad 2>/dev/null
```

---

## 8. 执行记录（2026-12-05 当天完成）

| 项 | 动作 | 结果 |
|---|---|---|
| C1 | 提交三天的产出 | 4 个 commit + 1 个索引 commit，已推送 GitHub |
| C2 | `cards/` 归档 | 7 个被取代的卡进 `archive/`，新增 `cards/README.md` |
| C3 | 笔记分目录 | 27 篇 → `platform` / `waveform` / `native-color` / `dither`，44 处引用已改，46 条链接 0 死链 |
| C4 | 删 `.venv-cad` | −634 MB；`.cache-cad` 保留（5 个制卡脚本的依赖） |
| A2/A3/A4/A5 | 索引与结论修正 | `tools/README.md` 新建；README 的抖动结论改为「实测色 + 色域映射」；4 处已删文件在笔记里标注；三篇互加后续链接 |
| B1 | 删 probe 中间图 | −122 MB（92 张；**CP64C / CA2 两套 normalized 保留**，它们是色板取样的基准图） |
| B2 | 删抖动缓存 | −70 MB（38 个 `.idx.npy`） |
| B3 | 瘦身对照目录 | −63 MB（7 个目录只留 `metrics.json` + 结论拼图 + 关键变体图 ≈ 20 MB） |
| B4 | 删构建目录 | −253 MB（`lut_probe/build`、`EDPHost/.build`、`enclosure/build`） |
| B5 | 删截图与未引用的 `image.h` | −40 MB |
| B6 | 删两份旧 SD 镜像 | −7.3 MB |

**仓库：1.6 GB → 467 MB。**

### 仍然保留的中间件（下次可继续看）

- `out/probe/*.jpg`（48 张面板照片，7.9 MB）：**唯一不可再生的证据**，别删。
- `out/probe/*/cells.json` + `out/calib/*.json`：测量与色板的原始数据。
- `out/calib` 顶层的旧预览图（`dscf1226_p64*.png`、`ppt02_p64*.png` 等，约 3 MB）：结论已被推翻，但留着作对照。
- `backups/factory-16mb-*.bin`（16 MB）：出厂固件整片备份，删了就找不回。
