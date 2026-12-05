# tools/ 索引

29 个脚本，按"这条链路在哪一步"分组。**加粗**的是现行主力，其余是配套或已作废。

## 1. 出图（上位机：照片 → 屏上像素）

| 脚本 | 用途 | 状态 |
|---|---|---|
| **`dither.py`** | 抖动库：调色板量化、误差扩散（FS/Stucki）、Bayer、两点混合、分层量化，附量化指标 | 现行，被下面三个调用 |
| **`cmp_dither.py`** | 6 色 vs 64 色对照实验：同一张图跑多组变体，输出渲染图 + `metrics.json` | 现行 |
| **`mk_cmp_sheet.py`** | 把多个抖动变体拼成对照图（整图缩略 / 1:1 细节裁切） | 现行 |
| `sweep_two_tier.py` | 分层抖动参数扫描（基础 6 色 + 中间色，θ 控制门槛） | 实验结论：收益不成立，保留备查 |
| `render_native.py` | 用实测原生调色板渲染照片（**无抖动**），附色卡供复测 | 参考 |
| `verify_swift_dither.py` | 逐字节验证 Swift 上位机的抖动/打包/CRC 与 Python 一致 | 回归用 |

`host/e6_convert.py` 在 `host/` 不在本目录：它是**现行 6 色出图管线**（含 EPD6BIN 打包），
`dither.py` 是它拆出来的通用版本。

## 2. 色板与选色

| 脚本 | 用途 | 状态 |
|---|---|---|
| **`pick_palette.py`** | 在 A2 候选池（176 个实测配方色）里按图像分布加权选 64 色 | 现行（结论：换名额收益不稳定，见笔记 §8） |
| `calibrate.py` | 从实测矩阵生成校准表与 N 色调色板 | 参考 |
| `dump_waveform_library.py` | 把 `make_edit_table.py` 的 preset 反解成可读轨迹字典 | 参考 |

## 3. 制卡（生成实验卡 → 烧录）

| 脚本 | 用途 | 状态 |
|---|---|---|
| **`make_edit_table.py`** | 生成"编辑遍"的 800 B 波形表（码 0–7 = 8 条轨迹），自带电荷闸门检查 | 现行，最核心的制卡工具 |
| **`gen_card.py`** | 把 `cards/*.json` 编译成固件用的 `card_data.c`（表 + 分段 + 像素平面） | 现行 |
| **`gen_layout.py`** | 生成校准图版面 `layout.json`（与 `lut_probe` 的图像生成公式一致） | 现行 |
| `make_chart.py` | 生成两遍 DTM 载荷的校准图 + 版面描述 | 被 `make_chart3.py` / A2 卡取代 |
| `make_chart3.py` | 三遍对照图（同一张照片里比两遍 vs 三遍） | 历史 |
| `archive_round.py` | 把一轮实验存档成自包含目录（波形表 + 版面 + 轨迹 + 实测色） | 现行（收尾用） |

## 4. 上板与取样（需要插板子）

| 脚本 | 用途 | 状态 |
|---|---|---|
| **`panel_capture.py`** | 面板照片归一化 + 网格取样（ArUco 找屏 → 透视校正 → 按格取中位色 → ΔE） | 现行，最重要的测量工具 |
| **`serial_capture.py`** | 抓 USB-Serial-JTAG 串口，可复位后从头抓 | 现行 |
| **`probe_parse.py`** | 解析 `lut_probe` 串口日志，把 `[HEX]` 行拼回二进制 | 现行 |
| `analyze_card.py` | 色卡照片分析：16×16 取样 + 互异色统计 + 与预期对照 | 被 `panel_capture.py` 覆盖 |
| `analyze_matrix.py` | 6×8 跃迁矩阵照片分析（手工网格拟合版） | 已被 `panel_capture.py` 取代 |

## 5. 构建、烧录、联调（shell）

| 脚本 | 用途 |
|---|---|
| `env.sh` | 进入项目环境：`source tools/env.sh` |
| `flash.sh` | 编译并烧录（默认 `firmware/e6_epd`） |
| `epd-server.sh` | 构建 / 烧录 / 监视 `firmware/epd_server` |
| `wifi-check.sh` | 构建 / 烧录 / 监视 WiFi 测试工程 |
| `backup-factory.sh` | 整片备份 16 MB 出厂固件（刷坏可写回） |
| `setup-idf.sh` | 一次性安装 ESP-IDF（默认 v5.4.4） |
| `fetch-submodules.sh` | 用 codeload tarball 补齐 ESP-IDF 子模块（代理下比 git pack 稳） |
| `mock_epd_server.py` | 本地假设备：按 `epd_server` 的 JSON 契约提供 HTTP，用于无硬件联调 |
| `make_app_icon.py` | 生成 EDPHost 的 macOS 图标（`.icns`） |

## 依赖

- Python 脚本统一用仓库内 `.venv`（`numpy` / `opencv-python` / `pillow` / `pyserial` / `esptool`）。
  跑法：`./.venv/bin/python tools/xxx.py ...`（直接 `python3 tools/xxx.py` 会用系统的 3.9，缺包）。
- `gen_card.py` / `make_edit_table.py` / `archive_round.py` / `dump_waveform_library.py` / `make_chart3.py`
  从 **`.cache-cad/ref/epaper-lut-research/tools`** 导入波形工具——这个目录是**依赖**，不是缓存，别删。
- 外壳建模要单独的 `build123d` 环境，命令见 [`../enclosure/README.md`](../enclosure/README.md) §8。
