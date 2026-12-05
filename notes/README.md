# notes/ 索引

按"你现在想干什么"找，不按时间。四个主题目录 + 两篇顶层。

## 顶层

| 文件 | 用途 |
|---|---|
| `cleanup-plan-2026-12-05.md` | 这轮整理的盘点与计划（A/B/C 三档动作） |

## platform/ — 板子、环境、固件

| 笔记 | 内容 |
|---|---|
| `port-13.3.md` | 13.3" GDEP133C02 移植记录：16 MB / PSRAM 配置、踩过的四个坑 |
| `dev-env.md` | macOS 上装 ESP-IDF 5.4.4 的实装记录 |
| `macos-env.md` | macOS + ESP32 环境（较早一版，与 dev-env 有重叠，保留作对照） |
| `board-check.md` | 开发板连接检查（USB / JTAG / SD / 电源） |
| `backup.md` | 出厂固件整片备份与回滚流程 |
| `analysis.md` | 两份官方 ESP32 示例代码分析 |
| `esp-idf-features.md` | ESP-IDF v5.4.4 功能盘点（选型参考） |
| `report.md` | 13.3" E6 产品调研（参数、供应链） |
| `epd-server.md` | 局域网刷屏固件 `epd_server` + Swift 上位机 |
| `sd-bridge.md` | SD 卡桥接固件，以及"目录打不开"的根因定位 |
| `wifi-check.md` | WiFi 连通性测试固件 |
| `browser-discovery.md` | 浏览器 UDP 发现试验（**历史**，已被上位机发现取代） |

## waveform/ — 波形与 LUT

| 笔记 | 内容 |
|---|---|
| `s6-waveform-format.md` | `0x20` 波形表 800 B 格式速查 |
| `lut-probe-2026-12-03.md` | 上板验证：LUT 可写、系统表读不出、RST 即回滚 |
| `lut-research-review.md` | 参考调研：epaper-lut-research 的逆向结论 |
| `tickey-48color-waveform.md` | TICKEY 48 色是怎么做的——波形是核心 |
| `waveform-library.md` | 由 preset 反解的轨迹库（256 色的来源） |
| `waveform-search-matrix.md` | 波形参数搜索矩阵（避免绕圈的总账） |

## native-color/ — 原生多色

| 笔记 | 内容 | 状态 |
|---|---|---|
| `native-color-progress.md` | 12-03 一晚的结论留档 | 历史（最早） |
| `native-color-roadmap.md` | 12 → 24 → 48 的路线与材料线索 | 参考 |
| `native-color-dimensions-summary.md` | 可调维度总结 v1（覆盖到 12-04 01:19） | 部分被 v2 修正 |
| `native-color-dimensions-v2.md` | v2：补机理探测并修正 v1 被推翻的结论 | **现行** |
| `color-ladder-2026-12-04.md` | 单色阶梯：红/绿/蓝的剂量曲线、16 列版 | 实验记录 |
| `card-composition-2026-12-04.md` | 色卡合成实验（96 格、多遍组合） | 实验记录 |

## dither/ — 出图与抖动

| 笔记 | 内容 | 状态 |
|---|---|---|
| `host-pipeline.md` | 上位机把图变成 E6 格式的完整链路 | 背景 |
| `jpg2bin-bench.md` | 设备端 JPG→EPD6BIN 性能测试 | 结论 |
| `dither-6c-vs-64c-2026-12-05.md` | 6 色 vs 64 色抖动：算法逐条对照、根因、修法、选色实验 | **现行** |

## 约定

- 实验记录带日期（`<主题>-YYYY-MM-DD.md`），概念性文档不带日期。
- 被推翻的笔记**不删**，在开头标"已由 xxx 取代"，正文保留当时的判断。
- 笔记里引用实验产物尽量指向 `out/` 下的相对路径；那些目录是可再生的，被清理时以笔记里的数字为准。
