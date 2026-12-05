# TICKEY 48 色墨水屏是怎么做的 —— 波形才是核心

> 调研时间：2026-11-10。结论基于公开网页、Modos 开源仓库、E Ink 相关文档与 GitHub 检索。
> 本文与仓库主线（S6 / GDEP133C02）的关系见第 8 节。

---

## 0. 结论速览

1. **产品身份**：「Tickey eink」= **ENILINX TICKEY**（公司 ENIAC / 易能，4 人团队），3.7" 720×480 彩色墨水屏挂件，ESP32-S3，48+ 种「原生」色，快刷 3 s / 全刷 13 s / 单色约 1 s。
2. **屏幕技术来自 Modos**（波士顿，开源电子纸公司，核心人物 Wenting Zhang / zephray），不是 E Ink 原厂模组，也不是普通 SPI 驱动 IC 方案。
3. **你的直觉是对的：核心不是 SPI 写控制字。** Modos 这类方案是**无控制器（controller-less）面板 + 并行总线直驱 + 由主控自己跑波形 LUT**。SPI 那套「发 0x10/0x13 数据 + 触发 0x20」只用在内置 TCON 的廉价小屏上，做不到 48 色。
4. **48 色的本质是波形工程（waveform engineering），不是硬件魔法**：同一块多颜料（multi-pigment）面板，换一条调好的波形就能从 6~7 色变成几十色。E Ink 自己就干过——**Spectra 6 通过新版波形把 6 色提升到 10 色**（同一块屏）。
5. **官方固件仍未公开**（截至 2026-11-10，GitHub 全站检索无 ENILINX 官方仓库）。目前唯一公开的 TICKEY 相关代码是第三方逆向项目 `jakehandy/c-ink`，但**它并没有实现彩色面板驱动**（只做到 SPI 脚本化驱动 + 探测引脚/init 表），文档里明确说 Modos 面板是并行波形驱动、需要 epdiy 式的波形后端。
6. 真正能拿来学波形的是 **Modos-Labs/Glider + Caster** 和 **vroland/epdiy**。

---

## 1. 产品基本盘

| 项 | 值 | 来源 |
|---|---|---|
| 屏 | 3.7"，720×480，48+ 原生色 | CNX / Hackster |
| 刷新 | 快刷 ~3 s，标准全刷 ~13 s，单色 ~1 s | ENILINX / CircuitDigest |
| 主控 | ESP32-S3，双核 LX7 @240 MHz，Wi-Fi4 + BLE5 | 同上 |
| 存储 | 标准版 8 MB，Modos 开发者版 **128 MB** | 同上 |
| 其他 | NFC ISO15693、360 mAh、3.8 mm / 45 g | 同上 |
| 驱动 | 明确写「powered by Modos」 | 官网首屏 |

值得注意的一条：**开发者版把存储从 8 MB 提到 128 MB**。720×480 4bpp 单帧只有 ~172 KB，128 MB 远超几帧帧缓存的需求。这个容量差异更像是为了**装多条长波形 + 多模式 + 温度分段表**（下文第 4 节解释为什么波形会很大）。

---

## 2. 为什么说「不是 SPI 写控制字」

电子纸面板分两类（Glider README 讲得很清楚）：

| | 内置控制器（带 TCON） | 无控制器 |
|---|---|---|
| 典型尺寸 | 1.02"~3.71"、4.2"、5.83"、7.5"、12.48" | 4.3"、6.0"、7.8"、10.3"、13.3"、25.3"、31.2" |
| 灰阶 | 一般 2 或 4 阶，极限 16 阶 | 16 阶（4bpp），最高 32 阶（5bpp） |
| 接口 | SPI | TTL/并行（或 LVDS/MiniLVDS/QSPI） |
| 波形 | 烧在面板/控制器里，通常不可改 | **由主控每次刷新现场播放** |
| 颜色上限 | 受控制器 LUT 长度限制，做不了复杂多颜料序列 | 只受波形长度和电源电压档数限制 |

48 色需要**几十~几百帧、多电压档的时序序列**，内置 TCON 的 LUT 容量和电压档根本放不下。所以 Modos 的路子必然是：

```
ESP32-S3 ──(并行 i80 / LCD_CAM)──> 源极驱动(4bit 电压码) + 栅极驱动
                │
                └── 波形 LUT（帧号 × 源状态 × 目标状态 → 电压码）
```

Modos 自己在 TICKEY 的宣传里也强调「我们（ENILINX + Modos）的驱动效果 vs 竞品」，卖点就是驱动/波形，不是屏。

---

## 3. 波形到底是什么

### 3.1 数据结构

波形 = 一张**三维查找表**：`lut[帧号][源灰阶/色][目标灰阶/色] → 本帧该给这个像素加什么电压`。

Glider README 给的实例（GDEW101C01 的 GC16 表，一行代表 6→13 的完整时序）：

```
6,13,  0,0,0,0,0,0,0,0,0,  2, 1,1,1,1,1,1,1,1,1,1, 2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,  1, 0
```

含义：38 帧；前 9 帧不动 → 提亮 1 帧 → 压暗 10 帧 → 提亮 16 帧 → 压暗 1 帧 → 停。
编码：`0` 不驱动 / `1` VNEG（往黑推）/ `2` VPOS（往白推）/ `3` GND。

真实 CSV 可以在 zephray/NekoInk 里看到：
`https://github.com/zephray/NekoInk/blob/master/waveform/gdew101_gd/test_M2_T0.csv`

### 3.2 播放逻辑

主控每帧做一次查表，帧计数器递增，直到波形跑完。想换模式（快刷 / 全刷 / 单色）**不是改代码，是换一张表**；温度补偿也是换表（每个温度区间一张）。

### 3.3 为什么会有「提亮—压暗—再提亮」这种奇怪序列

- **DC 平衡**：颜料是带电颗粒，长期净直流偏置会让它极化、拖影、寿命骤降。所以每条波形的电压积分必须≈0，这就是序列里必然出现反向脉冲的原因。
- **Shake-up 唤醒**：长时间静置后颜料会「粘住」，先用一串交替脉冲抖散，再精确定位。
- **过驱 + 回落**：先大电压把颗粒推到饱和位，再用小脉冲拉回目标灰阶，重复性更好。

---

## 4. 48 色是怎么来的（关键）

### 4.1 多颜料面板的物理基础

普通黑白屏：黑/白两种带电颗粒。
ACeP / Gallery / Spectra 这类多颜料屏：**同一像素里封装多种不同颜色的带电颗粒**（Gallery = CMYW 青品黄白，Spectra 6 = RYBW 红黄蓝白）。

不同颜料有**不同的电荷量 / 电泳迁移率**，所以：

- 加某个电压 × 持续 N 帧 → 只有迁移率在该区间的颜料被推动；
- 换一个电压档 → 推动另一批；
- **用不同电压档组合出的时序，就能把不同颜料堆叠到不同高度，从而混出不同颜色**。

这就是为什么多颜料屏的源极驱动是 **4 bit = 16 档电压**（Glider 里的 `OUTBPP=4`），而不是黑白屏的 2 档。供电也要多路高压：VPOS/VNEG 约 ±15 V，VGH 27 V，VGL −20 V（大屏能到 ±24 V / 35 V）。

### 4.2 颜色数 = 波形设计的产物

| 事实 | 含义 |
|---|---|
| E Ink **Spectra 6 通过新版波形把 6 色提到 10 色**（同一块屏，Glider README 明确记载） | 颜色数不是面板硬指标 |
| Gallery Palette 出厂 7 色，Wenting Zhang **改波形做到 512 色** | 上限远比厂商标称高 |
| Glider README 专门有一节「How to get more colors on ACeP — This is possible with a modified waveform」 | 官方文档承认这条路 |

所以 **TICKEY 的 48 色 = 一块多颜料面板 + 一条自己调的、能稳定收敛到 48 个目标色的波形**。

注意算一下：面板每帧每像素只有 4 bit（16 档电压），却能出 48 色 —— 因为**颜色是时间域的终态**，48 个稳定终态 × 16 档电压字母表完全够用。48 未必是 2 的幂，更像是一张**手工挑选的 48 项调色板**（每项对应一条终止序列），这也解释了为什么官方只敢说「48+」。

### 4.3 代价

颜色越多 → 波形越长 → 刷新越慢。这正好对上 TICKEY 的三个档位：

- ~1 s：单色（1 bit，波形最短）
- ~3 s：快刷彩色（少色 / 短波形 / 牺牲饱和度，必然有抖动）
- ~13 s：全彩 48 色（长波形）

长波形的极端案例：Gallery Plus / Spectra 6 的波形长达**几分钟、数千帧**；为此 E Ink 还做了「忽略源状态、只按目标存一条序列」的压缩（32×32=1024 条 → 32 条），**说明波形的存储开销是这类产品真正的工程瓶颈之一** —— 呼应 TICKEY 开发者版 128 MB 的配置。

---

## 5. 公开固件 / 代码的现状

### 5.1 官方：没有

- ENILINX 承诺「open-source firmware + 第三方固件平台」，但截至 2026-11-10 **没有公开 Git 仓库**（GitHub 全站检索 `tickey` 85 个仓库，无官方；无 enilinx 用户/组织）。
- 官方站点只有 App 下载、FAQ、Support，没有 BSP、没有 pinout、没有面板型号。
- 媒体（CNX）也注明：撰写时无仓库，预计众筹结束后放出。

### 5.2 第三方逆向：jakehandy/c-ink（唯一直接相关）

<https://github.com/jakehandy/c-ink>

这是一个跑在 TICKEY 上的自制固件（Claude 日程牌）。工程价值在于 `docs/hardware.md` 和 `tools/tickey-probe/`：

- **`tools/tickey-probe/probe.py`**：用 ESP32-S3 自带 USB-JTAG + OpenOCD，**在跑原厂固件时暂停 CPU、读 GPIO matrix / IO MUX 寄存器**，反推引脚角色；再从 flash dump 里扫描 init 表、猜控制器型号、生成 `tickey-board.json`。全程不写设备。
- **`firmware/components/cink_hal/src/panel_spi.cpp`**：一个**脚本化 SPI 面板驱动** —— 把 init 表/LUT 选择/RAM 命令/刷新触发做成 bytecode，存在板级 profile 里，换面板只换 profile 不重刷固件。
- 关键坦白（`docs/hardware.md`）：

  > 「A parallel (Modos-style) panel. ENILINX says the TICKEY uses a Modos driver, and Modos panels are usually driven by **waveforms over a parallel bus rather than through a controller chip**. If `analyze` reports `parallel`, the pin map is still right, but C-Ink needs an **epdiy-style waveform backend** for the S3's LCD peripheral before it can draw.」

  **即：这个项目也没能驱动彩色屏**，profile 格式里 `"type": "parallel"` 是预留的，固件目前直接拒绝。

所以：**TICKEY 的 48 色波形，没有任何公开实现。**

### 5.3 真正该读的：Modos 开源栈

| 仓库 | 内容 |
|---|---|
| **Modos-Labs/Glider** <https://github.com/Modos-Labs/Glider> | 硬件 + **一篇 12 万字符的 E Ink 长文**。`Understanding Waveform`、`Waveform Formats`、`Interchangeable Waveform Format (IWF)`、`Obtaining Waveform`、`Multi-Pigment Color Display`、`Dithering` 全在这。目前公认最全的公开电子纸驱动资料。 |
| **Modos-Labs/Caster** <https://github.com/Modos-Labs/Caster> | 开源 **FPGA 电子纸控制器**（原 gitlab.com/zephray/caster）。波形相关文件：<br>`rtl/wvfmlut.v`（波形 LUT 查表硬件）<br>`waveform/test_M{1..4}_T0.bin`（4096 B）/ `.mem`（12288 B）<br>`utils/mxc_waveform_asm/`（把 IWF 的 ini+csv 汇编成 .mem）<br>`utils/mxc_waveform_dump/`、`utils/wbf_waveform_dump/`（从二进制反解）<br>`utils/waveform_translate/translate.py`（波形状态编码转换）<br>`utils/waveform_5bpp_to_4bpp/convert.py` |

`.mem` 是逐字节的十六进制（每像素一个字节，低位是电压码），可以直接对着看时序。

#### 波形格式三条线

1. **`.wbf`** —— E Ink 官方分发格式，带 RLE 压缩。
2. **IWF**（Interchangeable Waveform Format）—— Modos 定义的**人类可读**中间格式：一个 `.iwf`（ini 描述符）+ 一堆 `PREFIX_TBx.csv`（`lut[src][dst][frame]`）。
3. 厂商专用二进制（Caster 的 `.mem`、各家 TCON 的私有格式）。

描述符字段直接暴露了架构：`BPP`（内部状态位宽，4 或 5）、`OUTBPP`（面板实际位宽，2 或 4）、`MODES`（模式数）、`TEMPS` / `TxRANGE`（温度分段）、`TABLES` / `TBxFC`（每张表的帧数）、`UNIDIR`（是否忽略源状态）。

#### 编码映射的坑

多电压屏在 wbf 里存的值**和真正发给面板的值不一样**：

```bash
python3 translate.py -p igzo input.iwf   # Gallery 3 / 氧化铟镓锌 TFT 屏
python3 translate.py -p e6   input.iwf   # Spectra 6
python3 translate.py -p pmv  input.iwf   # 把非多电压波形套到多电压屏上
```

例：Gallery 3 的 wbf 里存 `14`，实际要发 `2`。**这一点和你现在做 S6 直接相关**（见第 7 节）。

### 5.4 ESP32 上的参考实现：vroland/epdiy

<https://github.com/vroland/epdiy>（~2k star）

无控制器 EPD 的 MCU 端驱动，用 ESP32 的 **i80 并口**直接出波形。关键文件：

```
src/output_common/lut.c / lut.h       # LUT 构建与查表播放（含 8ppB→4bpp 展开表）
src/builtin_waveforms.c               # 内建波形
src/waveforms/epdiy_ED047TC1.h 等     # 每块屏一张波形头文件
scripts/epdiy_waveform_gen.py         # 由波形生成 C 头文件
scripts/waveform_hdrgen.py
```

这是「在 MCU 上跑波形」最成熟的开源样板。ESP32-S3 有同源的 **LCD_CAM** 外设，端口原理一致（这也是 c-ink 说要写「epdiy-style backend for the S3's LCD peripheral」的原因）。

---

## 6. 如果想复刻 / 挖出 TICKEY 的真实波形

### 6.1 硬件侧必须有的东西

1. **多路高压电源**：VPOS/VNEG（±15 V 级）、VGH/VGL（27 V / −20 V 级），常用 TPS65185 一类 PMIC 或分立 boost + 反相。
2. **并行数据通路**：S3 的 LCD_CAM（i80）→ 源极驱动器（4 bit 电压码 × 2 像素/字节），另需栅极时序（GD/GCLK/STV/LE/OE）。
3. **波形 LUT**：放 flash（这就是大容量 flash 的用处），按温度/模式切换。

### 6.2 拿到面板型号

目前公开资料**没有披露 TICKEY 用的具体面板型号**。3.7" 720×480 恰好是 E Ink 的老分辨率档（ET040TC1/2/3 都是 720×480），但那些是黑白 Pearl。Glider 的屏幕清单里紫外尺寸的彩屏只有 Spectra 3000/6 的大尺寸条目；48 色这种小尺寸多颜料屏更像是**定制/未公开型号**。想确认只能看实物排线丝印或拆解。

### 6.3 从设备里取波形

Modos 文档给的路子，按可行性排序：

1. **屏上带 flash**：直接 dump，`dd if=dump.bin of=waveform.wbf bs=1 skip=2182`（偏移按型号）。
2. **控制器带 SPI flash**（T1000/T2000/T2001 这类）：波形通常在那颗 flash 里，**有时还是二次压缩**的（wbf 本身的 RLE 之外）。
3. **整片固件 dump**：用 c-ink 的 `probe.py backup` 备份整片 flash，再在里面搜波形特征（帧数表、16 档电压码分布、`48` 长度的调色板）。注意：若 eFuse 关了 JTAG 或开了 secure boot / flash 加密，这条路会断。
4. **问厂商**：Modos 在 Discrod 上活跃（`https://discord.gg/6ktE6VxSyh`），ENILINX 承诺开源，众筹结束后大概率会放 BSP。

---

## 7. 和本仓库（S6 / GDEP133C02）的关系

这是最容易踩坑的地方，区分清楚：

| | TICKEY（Modos） | 本仓库 GDEP133C02 |
|---|---|---|
| 面板类型 | 无控制器多颜料，并行直驱 | **内置双驱动 IC**（Master/Slave 各 600 列），SPI |
| 波形位置 | 主控 flash，自己播放 | **固化在面板/IC 侧**，由 E Ink/佳显提供 |
| 能否改波形 | 能，这是核心竞争力 | 一般不能，除非拿到 `.wbf` 且有能装它的控制器 |
| 4bpp 含义 | 每帧 16 档电压 | 每像素一个 4bit **颜色索引**（6 色/10 色只是编码值） |
| 颜色数 | 波形决定 | 波形 + 面板物理决定 |

**结论**：你现在这套 S6 方案（控制器 + SPI + 4bpp 索引）**做不出 48 色**，因为控制器只接受有限的 LUT 长度和固定的电压档，跑不了长多电压序列。要在 S6 面板上「多榨几个颜色」，唯一的现实路径是拿到 E Ink 的新版 `.wbf`（也就是把 6 色升到 10 色的那条），而这一步通常得走原厂渠道。

反过来，如果目标是自研 48 色产品，路数是 **买无控制器多颜料面板 + 自建并行驱动 + 自己写波形工具链**，参考栈就是 Glider/Caster（理解 + 工具）+ epdiy（MCU 端）。

> **2026-12-03 修订**：上面这条结论的前提被实测推翻了一半。上板验证发现 **`0x20` 寄存器波形表是可写的**
> （先置 PSR 选择位 `DF E9` 再写 800 B，刷新时长精确等于表帧数；见 [lut-probe-2026-12-03.md](lut-probe-2026-12-03.md)）。
> 所以"S6 改不了波形、只能等原厂 `.wbf`"不再成立。
>
> 但"48 色"仍然很难，**卡点换了**：不是表改不了，而是我们的像素只有 **8 条轨迹**可选
> （无控制器屏是每像素每帧 16 档电压）。可达色数 ≈ 轨迹数 × 先验可分辨档数，实测参考项目
> 单遍 35 态、两遍 31–37 态。详见 [native-color-roadmap.md](../native-color/native-color-roadmap.md)。

---

## 8. 关键参考链接

- TICKEY 官网 <https://enilinxtickey.com/>
- CNX 报道 <https://www.cnx-software.com/2026/09/17/enilinx-tickey-esp32-s3-color-e-paper-badge-with-open-firmware/>
- Hackster 报道 <https://www.hackster.io/news/enilinx-s-tickey-is-a-modos-driven-espressif-esp32-s3-powered-smart-ticket-shaped-epaper-display-ff167a0e5daa>
- **Glider README（最重要）** <https://github.com/Modos-Labs/Glider>
- Caster（FPGA EPDC） <https://github.com/Modos-Labs/Caster>
- glider-api <https://github.com/Modos-Labs/glider-api>
- epdiy <https://github.com/vroland/epdiy>
- c-ink（TICKEY 逆向） <https://github.com/jakehandy/c-ink>
- NekoInk 真实波形 CSV <https://github.com/zephray/NekoInk>
- E Ink 模式说明（GC16/DU4/GL16/REGAL 定义） <https://www.waveshare.net/w/upload/c/c4/E-paper-mode-declaration.pdf>
- E Ink 原理动画 <https://www.eink.com/tech/detail/How_it_works>
- Modos Discord <https://discord.gg/6ktE6VxSyh>

---

## 9. 仍需验证 / 存疑

- [ ] TICKEY 面板的具体型号与接口（并行 TTL？QSPI？几 bit？）—— 无公开资料，需实物或等 BSP。
- [ ] 48 色是 48 个离散终态，还是含抖动的感知色数。官方措辞是「48+ native」「results vary by mode and content」，倾向后者有水分。
- [ ] 单色 1 s 是否走独立 1-bit 波形（大概率是）。
- [ ] ESP32-S3 单核跑 720×480 的 i80 波形播放 + 每帧查表，带宽/内存是否够（epdiy 在 ESP32 上已验证可行，S3 更强，应该没问题，但帧率上限待测）。
- [ ] 官方固件/BSP 是否已随发货放出 —— 需持续盯 GitHub 与官网。
