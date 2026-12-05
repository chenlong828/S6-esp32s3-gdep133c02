# epd_server —— 13.3" 电子纸局域网刷屏固件

把 **GDEP133C02（13.3" E Ink Spectra 6，1200×1600）** 做成一台局域网显示终端：
上位机广播找到它 → HTTP 传一张已经抖动打包好的图 → 固件写 SD 卡 → 刷到屏幕上。

本工程把仓库里已经分别验证过的四块能力合到一个固件里：

| 能力 | 来源工程 | 本工程文件 |
|---|---|---|
| 面板驱动（双 IC、4bpp、DTM/DRF） | `firmware/e6_epd` | `main/GDEP133C02.c`、`main/epd_panel.c` |
| SD 卡挂载（SPI3 + FATFS，绝不格式化） | `firmware/sd_bridge` | `main/sd_card.c` |
| WiFi STA + UDP 发现（端口 3232） | `firmware/wifi_check` | `main/wifi_sta.c`、`main/discovery.c` |
| EPD6BIN 出图格式 | `host/e6_convert.py` | `main/image_store.c`（校验） |

---

## 1. 四个任务

需求里的三段链路在固件里就是三个独立任务，互相只通过队列和一两个状态变量打交道：

```
上位机 ──UDP 3232 广播──▶ ┌──────────────────────────────┐
                          │ 任务 1  discovery.c          │
上位机 ◀─回包(IP/MAC/端口)─│ recvfrom → 校验魔数 → 单播回包 │
                          └──────────────────────────────┘

上位机 ──HTTP POST 960018B─▶ ┌─────────────────────────────────────┐
                             │ 任务 2  upload_server.c (httpd 任务) │
                             │ 边收边算 CRC → incoming.part         │
                             │ → 校验头 → rename 到 history/        │
                             │ → 原子更新 current → 投递刷屏队列     │
                             └───────────────┬─────────────────────┘
                                             │ xQueueSend(display_job)
                                             ▼
                             ┌─────────────────────────────────────┐
                             │ 任务 3  display_task.c               │
                             │ 取最新一张 → 读满 960018 B 到 PSRAM   │
                             │ → CRC/头校验 → init/reinit → DTM/DRF │
                             └─────────────────────────────────────┘

                             ┌─────────────────────────────────────┐
                             │ 任务 4  power_mgr.c（空闲休眠）       │
                             │ 空闲 5 s → Wi-Fi MIN_MODEM          │
                             │ 空闲 60 s → 面板 POF + PWR 断电      │
                             │ 刷屏/上传期间持 NO_LIGHT_SLEEP       │
                             └─────────────────────────────────────┘
```

| 任务 | 触发 | 阻塞点 | 优先级 |
|---|---|---|---|
| 1 发现 | 收到 UDP 广播查询 | `recvfrom` | 4 |
| 2 接收 | 收到 HTTP 请求 | `httpd_req_recv` / SD 写 | 5（httpd 默认） |
| 3 刷屏 | 队列里有任务 | 面板 BUSY 轮询（**实测 ≈30 s**） | 6 |
| 4 休眠 | 1 s 周期 | `vTaskDelay` | 2 |

任务 4 的细节见 §12「空闲休眠与唤醒」。

**只刷最新一张**：队列深度 4，刷屏任务每次取完当前任务后会把队列里排队的旧任务都丢掉。
连续上传三张时，用户要的是最后一张，而不是每张等 30 s。

---

## 2. 硬件与资源

| 项 | 值 |
|---|---|
| 板子 | 佳显 ESP32-133C02-IL（ESP32-S3R8，16 MB Flash / 8 MB PSRAM） |
| 面板 | GDEP133C02，1200×1600，6 色，4bpp，整帧 **960 000 B**，实测刷新 **29~30 s** |
| 面板 SPI | SPI2，SCK=9 MOSI=41 MISO=40 CS_M=18 CS_S=17 RST=6 DC=2 BUSY=7 PWR=45，**10 MHz** |
| SD 卡 | SPI3，CS=15 MOSI=3 MISO=5 SCK=8，**10 MHz**，FAT32，**固件绝不格式化** |
| 单帧容器 | EPD6BIN：18 B 头 + 960 000 B，即 **960 018 B** |
| 固件大小 | 约 843 KB（分区 4 MB，剩余 80%） |

内存分布：

| 用途 | 大小 | 位置 |
|---|---|---|
| 任务 3 整帧缓冲 | 960 018 B | PSRAM（`MALLOC_CAP_SPIRAM`） |
| 任务 2 接收缓冲 | 8 KB | PSRAM，失败回退内部 RAM |
| 面板 DMA 中转 | 300 B | 内部 DMA 内存（驱动要求） |
| httpd 任务栈 | 12 KB | 内部 RAM |

---

## 3. 目录结构

```
firmware/epd_server/
├── CMakeLists.txt
├── sdkconfig.defaults        16 MB Flash / 8 MB PSRAM / USB-Serial-JTAG 控制台
├── partitions.csv            nvs / phy_init / factory 4 MB
└── main/
    ├── CMakeLists.txt        从仓库根 .env 注入 WiFi 凭据
    ├── wifi_secrets.h.in
    ├── epd_config.h          端口、路径、开关集中在这里
    ├── main.c                启动编排
    ├── wifi_sta.c/.h         STA 连接 + 指数退避重连
    ├── discovery.c/.h        任务 1
    ├── sd_card.c/.h          FATFS 挂载
    ├── GDEP133C02.c/.h       面板驱动（从 e6_epd 移植）
    ├── epd_panel.c/.h        首次 init / 之后 reinit 的封装
    ├── image_store.c/.h      SD 布局、EPD6BIN 校验、原子归档
    ├── display_task.c/.h     任务 3
    ├── upload_server.c/.h    任务 2 + HTTP API
    ├── epd_state.c/.h        全局状态快照 + 状态 JSON
    └── crc32.c/.h            zlib 同款 CRC32（与上位机对得上）
```

---

## 4. 构建与烧录

```bash
cp .env.example .env          # 填 WIFI_SSID / WIFI_PASSWORD（首次）
./tools/epd-server.sh build   # 只编译
./tools/epd-server.sh all     # 编译 + 烧录 + 监视（Ctrl+] 退出）
```

手动：

```bash
. tools/env.sh
cd firmware/epd_server
idf.py set-target esp32s3
idf.py build
idf.py -p /dev/cu.usbmodem1101 flash monitor
```

> 本固件会覆盖板上原有的 `e6_epd` / `sd_bridge` 固件。要刷回去，分别进对应目录
> `idf.py flash` 即可（分区表不同，`idf.py flash` 会连分区表一起写）。

---

## 5. 启动流程

```
app_main
 ├─ epd_state_init                    状态模块
 ├─ nvs_flash_init                    WiFi 驱动需要
 ├─ wifi_sta_start                    STA 连接（非阻塞，断线自动重连）
 ├─ sd_card_mount                     失败不致命，管理接口会报告
 │   └─ image_store_init              建 /sdcard/epd、清理残留临时文件
 ├─ display_task_start                任务 3 就位（整帧缓冲在这里分配）
 │   └─ boot_restore_last_image       有 current 就立刻排队重刷
 ├─ upload_server_start               任务 2（HTTP，绑定 0.0.0.0）
 └─ discovery_start                   任务 1（UDP）
```

**网络先起、刷屏后动**：面板没接好或 SD 没插，都不影响上位机发现设备；
状态接口会如实报告 `panel.ready` / `sd.mounted`，上传会返回 503 而不是假装成功。

启动日志示例：

```
I (312) main:  epd_server v1.0.0 —— GDEP133C02 局域网刷屏固件
I (322) main:  发现 UDP 3232 ｜ HTTP 80 ｜ 主机名 epd-133c02
I (702) sd_card: SD 卡已挂载：/sdcard
I (712) store: 图片仓库就绪：/sdcard/epd/history（已归档 3 张）
I (732) display: 整帧缓冲 960018 字节已就绪
I (842) http: HTTP 服务已启动：端口 80（7 个接口）
I (852) discovery: UDP 发现服务已启动：端口 3232，回包 HTTP 端口 80
I (2862) wifi: DHCP 成功：IP=192.168.1.50（http://192.168.1.50:80/）
I (2902) main: 设备已就绪：在浏览器打开 http://192.168.1.50/ 或用 Swift 上位机自动发现
I (3102) display: 开机恢复：准备重刷 20261107-153012.bin（960018 字节）
```

---

## 6. HTTP API

端口 `EPD_HTTP_PORT`（默认 80）。所有响应都是 JSON；错误响应统一为
`{"ok":false,"error":"<code>","message":"<中文说明>"}`。

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/` | 纯文本 / HTML 状态页，浏览器直接看 |
| GET | `/api/v1/status` | 完整 JSON 状态 |
| POST | `/api/v1/image` | **上传一帧**（body = 960 018 B 的 EPD6BIN） |
| GET | `/api/v1/image?file=xx.bin` | 下载归档文件 |
| GET | `/api/v1/history` | 归档列表（文件名倒序） |
| POST | `/api/v1/display?file=xx.bin` | 重新显示某张归档（202），并把 `current` 指向它 |
| POST | `/api/v1/clear?color=white` | 整屏单色（202），同时清掉 `current` |
| POST | `/api/v1/power?action=sleep` | **调试用**：立刻让面板断电休眠；`action=activity` 只重置空闲计时 |

### 6.1 上传

```bash
curl -X POST http://192.168.1.50/api/v1/image \
     -H "Content-Type: application/octet-stream" \
     -H "X-Image-Name: 20261107-153012-genshin01.bin" \
     -H "X-Timestamp: 1794123012" \
     -H "X-Crc32: e7ae39ec" \
     --data-binary @out/genshin01.bin
```

| 请求头 | 必填 | 说明 |
|---|---|---|
| `Content-Length` | 是 | 必须正好 960 018 |
| `X-Image-Name` | 否 | 归档文件名，**建议带本地时间**；非法名字会被替换成 `img-<uptime>.bin`，重名自动加 `-1`、`-2` |
| `X-Timestamp` | 否 | Unix 秒，写进 `current` 元数据，供状态接口显示；缺失则为 0 |
| `X-Crc32` | 否 | 整文件 CRC32（十六进制）；给了就校验，不一致直接 400 |

成功（200）：

```json
{
  "ok": true,
  "file": "20261107-153012-genshin01.bin",
  "bytes": 960018,
  "crc32": 3722463389,
  "saved_at": 1794123012,
  "received_ms": 2210,
  "queued": true
}
```

`queued=false` 表示已安全落盘，但刷屏队列当时满了（没有自动上屏，可再用
`/api/v1/display` 触发）。

失败：

| HTTP | error | 含义 |
|---|---|---|
| 400 | `bad_length` / `bad_format` | 字节数不对 / 不是单帧 EPD6BIN / 尺寸不是 1200×1600 |
| 400 | `crc_mismatch` | 传输过程中丢字节 |
| 409 | `upload_busy` | 已有一次上传在进行（串行化） |
| 408 | `recv_timeout` | 收包超时（20 s 无数据，重试 3 次后放弃） |
| 503 | `sd_unavailable` / `sd_write_failed` / `commit_failed` | 卡没挂载、写失败、归档失败 |

### 6.2 状态

```json
{
  "ok": true,
  "device": "GDEP133C02",
  "firmware": "1.0.0",
  "hostname": "epd-133c02",
  "ip": "192.168.1.50",
  "mac": "aa:bb:cc:dd:ee:ff",
  "uptime_s": 42,
  "http_port": 80,
  "discovery_port": 3232,
  "panel": { "width": 1200, "height": 1600, "colors": 6,
             "frame_bytes": 960000, "ready": true, "awake": true },
  "sd": { "mounted": true, "total_bytes": 7861305344, "free_bytes": 7000000000 },
  "display": { "busy": false, "refresh_count": 3,
               "last_refresh_ms": 16520, "last_refresh_uptime_s": 30,
               "last_error": "ESP_OK",
               "current_name": "20261107-153012-genshin01.bin",
               "current_crc": 3722463389,
               "current_saved_at": 1794123012,
               "current_bytes": 960018 },
  "upload": { "active": false, "received": 0, "total": 0,
              "ok_count": 3, "fail_count": 0,
              "last_bytes": 960018, "last_ms": 2210 },
  "power": { "state": "sleep", "panel_awake": false,
             "auto_light_sleep": true, "wifi_min_modem": true,
             "usb_guard": true, "usb_connected": false,
             "idle_ms": 65000, "panel_sleep_after_ms": 60000,
             "sleep_count": 2, "wake_count": 1,
             "light_sleep_count": 1520, "light_sleep_ms": 68000,
             "last_wake": "http status" }
}
```

`power.state` 取值：`active`（有任务 / 5 s 内有请求）、`idle`（空闲但面板还没断电）、
`sleep`（面板已断电）。`light_sleep_count` / `light_sleep_ms` 来自 esp_pm 的
light sleep 回调，是芯片真的睡下去的直接证据。

上位机就是靠 `display.busy` + `display.current_name` 判断“刷完了没有”。

---

## 7. 发现协议（任务 1）

和 `firmware/wifi_check` / `host/discover.py` **完全一致**（未改字段），只有
`http_port` 从 0 变成了本固件的 HTTP 端口：

```
查询 12 B（上位机 → 255.255.255.255 或子网广播 :3232）
  0  8  "EPD6DISC"
  8  1  version = 1
  9  1  type    = 0x01
  10 2  nonce（u16 BE）

应答 25+N B（设备 → 来源地址单播）
  0  8  "EPD6DISC"
  8  1  version = 1
  9  1  type    = 0x02
  10 2  nonce 回显
  12 4  IP（u32 BE）
  16 6  STA MAC
  22 2  HTTP 端口（u16 BE）   ← 本固件填 80
  24 1  hostname 长度 N
  25 N  hostname（UTF-8）
```

```bash
./.venv/bin/python host/discover.py           # 已验证过的发现工具
```

---

## 8. SD 卡布局

```
/sdcard/epd/
├── current                 当前应显示的图（文本元数据，原子替换）
├── incoming.part           上传中的临时文件（启动时清理）
└── history/
    ├── 20261107-153012-genshin01.bin
    ├── 20261107-160044-DSCF1172.bin
    └── ...
```

`current` 内容：

```
name=20261107-153012-genshin01.bin
crc32=e7ae39ec
saved_at=1794123012
bytes=960018
```

**写入顺序**（任何一步失败都不会留下“半截图”）：

1. 收包 → `incoming.part`，边收边算 CRC，`fflush` + `fsync`；
2. 校验魔数 / 宽高 / 帧数 / 总长度（可选再对 `X-Crc32`）；
3. `rename(incoming.part → history/<唯一名>.bin)`（同目录原子）；
4. 写 `current.tmp` → `fsync` → `remove(current)` → `rename` 成 `current`（几毫秒空窗）；
5. 投递刷屏任务。

断电只会造成两种结果：要么 `current` 还是旧的（旧图继续用），要么新文件已经在
`history/` 里但 `current` 没更新（下次上传会继续用新名字，不会覆盖）。

`/api/v1/display` 会把 `current` 指向重新显示的那张；`/api/v1/clear` 会删掉
`current`——所以清屏之后重启不会又把旧图刷回来。

**归档策略**：每次上传都留一份，按文件名倒序（文件名带上位机本地时间戳），
不做轮转；一张 0.92 MB，7 GB 卡能放约 7600 张。

> 坑：FATFS 的 `f_rename` 在**目标文件已存在**时返回 `FR_EXIST`（POSIX 的 `rename`
> 是覆盖语义）。所以 `current` 的原子更新必须先 `remove` 旧文件再 `rename`；图片归档
> 用唯一文件名，不受影响。

---

## 9. 刷屏时序

任务 3 每刷一帧：

1. `fopen` 归档文件，一次性 `fread` 960 018 B 到 PSRAM；
2. 校验 EPD6BIN 头 + CRC32（与上传时记录的值比对）；
3. 第一次 → `gdep133c02_init()`（建 SPI2 + 完整上电时序）；
   之后每次 → `gdep133c02_reinit()`（复位 + 整套初始化命令，厂家多帧示例同款）；
4. Master 取每行前 300 B、Slave 取后 300 B，各发 1600 行 `DTM`；
5. `PON → DRF → POF`，全程轮询 BUSY，单帧实测 29~30 s（规格书写 ~12 s，本板 13.3" 实际更慢）；
6. 更新 `epd_state`（`busy=false`、`current_name`、耗时）。

刻意**不在两帧之间调用 `gdep133c02_sleep()`**：厂家 13.3" 多帧示例就是
`initEPD() → 刷 → POF → 下一帧再 initEPD()`；`sleep()` 会把 `PWR_PIN` 拉低，
而 `panel_setup()` 不会重新拉高，频繁刷屏时反而会卡在 BUSY。

---

## 10. 设计取舍

| 选择 | 原因 |
|---|---|
| **上位机做缩放/抖动，固件只收成品** | 设备端 JPG→6 色实测 18.2 s（见 `notes/dither/jpg2bin-bench.md`），而且官网工具链本来就是“抖一次、谁都不再动” |
| **整帧读进 PSRAM 再刷** | 驱动按行跨 600 B 取 300 B，整帧连续最省事；960 KB 对 8 MB PSRAM 很小 |
| **HTTP 而不是裸 TCP** | 发现回包里本来就预留了 http 端口字段；`curl`、浏览器、URLSession 都能直接用，错误码也够表达“卡没插 / CRC 错 / 忙” |
| **只接受单帧** | 需求是“一次一张”；多帧轮播在这里没有产品价值，反而让队列语义变复杂 |
| **只刷最新** | 用户连传多张时，中间那些没有观看价值；每张 30 s 等不起 |
| **上传必须落盘成功才算成功** | “先显示再存”会在断电后丢图；图片先落到 `history/` 唯一文件名，`current` 只是指针 |
| **开机自动重刷最后一张** | `EPD_BOOT_RESTORE=1`；电子纸断电保画面，但重启后重刷一次能保证“上电一定有内容”。想省刷新次数改成 0 |

---

## 11. 验证状态

### 固件（2026-11-07，真机 ESP32-133C02-IL）

板子：ESP32-S3R8，WiFi `your-ssid`，DHCP 得到 `192.168.1.50`，SD 卡 7.5 GB。

| 项 | 结果 |
|---|---|
| 启动 | PSRAM 8 MB、SD 挂载、WiFi 3 s 内拿到 IP、HTTP / 发现同时就绪 |
| 发现 | `host/discover.py` 2 s 内找到 `192.168.1.50 / aa:bb:cc:dd:ee:ff / epd-133c02 / 80` |
| 上传 | 960 018 B 单张，设备端 **5.7~7.7 s**（约 1.0~1.3 Mbps） |
| 落盘 | 归档文件用 `GET /api/v1/image` 取回，与原文件**逐字节一致**（CRC `081107dd`） |
| 刷屏 | **29.4~30.0 s**，`refresh_count` 递增，`current_name` / `current_crc` 正确 |
| 开机恢复 | 断电重启后自动重刷最后一张（约 30 s） |
| 连续上传 | 两次紧接上传都成功（修复了 FATFS `rename` 的 `EEXIST` 问题） |
| 队列 | 刷屏期间到达的图按顺序刷完；有多张排队时只刷最新 |
| 重刷归档 | `POST /api/v1/display?file=` 生效，并把 `current` 指向该文件 |
| 清屏 | 未在真机验证（会让屏幕变白 30 s，需要时自行点一下） |
| 空闲休眠 | 空闲 60 s 后 `power.state=sleep`、`panel_awake=false`、`sleep_count+1`，日志 `面板已休眠（PWR=0，画面保留）` |
| 休眠唤醒（状态查询） | 休眠中 `GET /api/v1/status` 成功返回，`wake_count+1`、`last_wake="http status"`；**面板保持断电**（电子纸画面不受影响） |
| 休眠唤醒（上传刷新） | 休眠中上传 960 018 B 用 **6165 ms**，随后日志 `面板重新上电` → `重新初始化面板（从断电休眠唤醒）` → 刷新 **30144 ms**，`refresh_count` 递增 |
| 自动 light sleep | 关闭 USB 保护项的测试构建下，`light_sleep_count` / `light_sleep_ms` 持续增长（20 s 间隔 +696 次、+16.9 s），期间 USB 串口掉线但 HTTP 仍可随时唤醒 |
| WiFi 省电切换 | 忙时 `PS_NONE`（上传优先），空闲 5 s 后 `MIN_MODEM`，日志可见 `Set ps type: 1` |

### 上位机

- 抖动 / 打包 / CRC 与 `host/e6_convert.py` 逐字节一致（`tools/verify_swift_dither.py`）。
- HTTP 契约用 `tools/mock_epd_server.py` 全通过（status / upload / history / display / clear）。
- `--oneclick-selftest` 直打真机：0.13 s 转换 + 6.5 s 上传，屏幕上屏成功。
- GUI 的点击/拖拽手势无法在本环境自动操作，已用离屏渲染（`--render-crop`）和
  headless 自检覆盖布局与算法路径。

## 12. 空闲休眠与唤醒

### 12.1 原理：为什么不是 deep sleep

“被 HTTP 请求唤醒”和“ESP32 深睡”不能同时成立：deep sleep 会关掉 Wi-Fi 和大部分
RAM，HTTP 栈不存在，只能靠 GPIO / RTC 定时器醒来。要保留“随时能被 HTTP 叫醒”，
必须让 Wi-Fi 保持关联，用 **modem sleep + esp_pm 自动 light sleep**：

| 模式 | 平均电流（ESP32-S3 官方表，160 MHz） | 保持关联 | HTTP 可达 |
|---|---|---|---|
| 现状前：`PS_NONE` + 无 PM | 约 90–100 mA（估算） | 是 | 即时 |
| Modem-sleep | 38.2–40.1 mA（DTIM10–1） | 是 | ≤ 1 个 DTIM |
| Modem-sleep + DFS | 19.5–20.7 mA | 是 | ≤ 1 个 DTIM |
| **Auto Light-sleep + Modem-sleep（本方案）** | **0.93–2.45 mA** | **是** | **≤ 1 个 DTIM（约 100–300 ms）** |
| Deep-sleep | 6.8 µA | 否 | 否（只能定时/按键/外部 GPIO 唤醒） |

> 官方数字来自 ESP-IDF 文档 `low-power-mode-wifi.rst` 的 ESP32-S3 实测表，测试环境
> 未必含 8 MB octal PSRAM；本板实际值应以功率计为准（见 12.8）。

关键机制：station 进入 PS 模式后，AP 缓存发往它的单播帧并在 TIM/DTIM 中置位；
芯片在 DTIM 前自动醒来收帧，Wi-Fi 驱动把包交给 lwIP。所以：

- `GET /api/v1/status`、`POST /api/v1/image` → 能唤醒；
- UDP 广播发现包 `EPD6DISC` → DTIM 后广播，能收到；
- ICMP ping → 单播缓存，也能唤醒。

**休眠任务不调用 `esp_light_sleep_start()`**：手动睡会绕过 Wi-Fi 的 DTIM 调度，
先掉关联，也就收不到 HTTP 了。是否真的睡由 `esp_pm` 在系统空闲时决定。

### 12.2 时间线

```
最后一次活动（HTTP / 发现 / 刷屏 / 上传）
  │
  ├─ 0 ~ 5 s     ACTIVE：Wi-Fi PS_NONE，持 NO_LIGHT_SLEEP
  ├─ 5 ~ 60 s    IDLE：Wi-Fi MIN_MODEM，释放锁，允许自动 light sleep
  └─ > 60 s      SLEEP：面板 POF + PWR 断电；芯片继续自动 light sleep
```

- 任何 HTTP 请求或发现包都会重置计时；刷屏/上传期间计时不前进（忙时也不睡）。
- 状态查询**不会**给面板上电（电子纸断电保画面，查询没必要点亮 1 A 级面板电源）；
  只有下一次刷屏任务才重新上电+初始化。
- 两个阈值在 `main/epd_config.h`：`EPD_WIFI_PS_IDLE_MS`、`EPD_PANEL_SLEEP_MS`。

### 12.3 面板休眠/唤醒时序

休眠（`gdep133c02_sleep()`）：

```
POF(0x02) + 0xA5 → 等 BUSY → CS/DC/RST 拉低 → BUSY 改上拉输入 → PWR(GPIO45) 拉低
```

- POF 关掉面板内部升压（待机 6.58 µA），PWR 再切负载开关（深睡 0.70 µA 量级）。
- 断电前把面板侧输入拉低，避免 3.3 V 经面板 ESD 二极管倒灌；BUSY 上拉避免悬空漏电。
- 电子纸断电保画面，休眠不影响显示内容。

唤醒（`epd_panel_prepare()` → `panel_setup()`）：

```
PWR 拉高 → 等 50 ms → RST 三段脉冲 → 整套初始化命令 → 正常 DTM/DRF
```

> 这是本功能修的一个老坑：`panel_setup()` 原来不会重新拉高 PWR，所以直接在两帧之间
> `sleep()` 会卡 BUSY。现在 `panel_setup()` 会先检查 `s_powered`，必要时上电并等待。

### 12.4 代码位置

| 文件 | 作用 |
|---|---|
| `main/power_mgr.c` / `.h` | `esp_pm_configure`、休眠任务、活动/忙碌计数、状态上报、light sleep 回调统计 |
| `main/GDEP133C02.c` | `panel_setup()` 自动上电；`gdep133c02_sleep()` 断电时序；BUSY 上拉 |
| `main/epd_panel.c` / `.h` | 面板互斥锁 + `s_asleep` 状态；`epd_panel_sleep()`；prepare 自动唤醒 |
| `main/display_task.c` | 刷屏前后 `power_mgr_busy_enter/exit`，面板锁包住 prepare+display |
| `main/upload_server.c` | 每个 handler 入口 `power_mgr_note_activity()`；上传 busy；`POST /api/v1/power` |
| `main/discovery.c` | 有效发现包算活动 |
| `main/epd_state.c` / `.h` | `power` 字段与 JSON |
| `main/epd_config.h` | 阈值、任务栈/优先级、PM 频率范围 |
| `sdkconfig.defaults` | `CONFIG_PM_ENABLE`、`CONFIG_FREERTOS_USE_TICKLESS_IDLE`、`CONFIG_PM_SLP_IRAM_OPT`、`CONFIG_PM_LIGHT_SLEEP_CALLBACKS`、`CONFIG_USJ_NO_AUTO_LS_ON_CONNECTION` |

### 12.5 调试与状态

```bash
# 立刻休眠（不用等 60 s）
curl -X POST "http://<ip>/api/v1/power?action=sleep"

# 只看功耗字段
curl -s http://<ip>/api/v1/status | \
  python3 -c "import json,sys; print(json.load(sys.stdin)['power'])"
```

`power` 字段含义见 §6.2。验收时重点看：

- `state` 会在 `active → idle → sleep` 之间迁移；
- 面板断电后 `panel.awake=false`、`panel_awake=false`、`sleep_count` 递增；
- 休眠中发任意请求，`wake_count` 递增、`last_wake` 记录来源，但 `panel_awake` 仍为 false；
- 关闭 USB 保护项后 `light_sleep_count` / `light_sleep_ms` 持续增长，是芯片真的睡了的证据。

### 12.6 实测（2026-11-07，真机）

| 项 | 结果 |
|---|---|
| 空闲 60 s 后 | 日志 `面板已休眠（PWR=0，画面保留）`；`power.state=sleep`、`panel_awake=false`、`sleep_count=1` |
| 休眠中状态查询 | 成功返回；`wake_count=1`、`last_wake="http status"`、`panel_awake=false`（面板没被点亮） |
| 休眠中上传 | 960 018 B 用 6165 ms；随后 `面板重新上电` → `重新初始化面板（从断电休眠唤醒）` → 刷新 30144 ms |
| 自动 light sleep | 测试构建（关 USB 保护）下 20 s 内 `light_sleep_count` +696、`light_sleep_ms` +16.9 s；期间 USB 串口掉线，HTTP 仍正常唤醒 |
| WiFi 省电 | 忙时 `PS_NONE`；空闲 5 s 后日志 `Set ps type: 1` + `Wi-Fi 省电：MIN_MODEM` |
| 回归 | 上传时间、刷新时间（29.6–30.1 s）、CRC、`current_name`、开机恢复均与改前一致 |

### 12.7 部署注意

1. **USB 保护项**：`CONFIG_USJ_NO_AUTO_LS_ON_CONNECTION=y` 时，只要 USB 主机在发
   SOF（插电脑调试），芯片就不自动睡——这是故意的，否则 light sleep 会让
   USB-Serial-JTAG 掉线（实测掉线后系统里 `/dev/cu.usbmodem*` 直接消失，需要重插/复位才能恢复）。
   部署时用**充电器/独立 5 V**（无 USB 枚举）即可正常休眠；也可以用只供电的
   USB 线。用电脑供电又想要休眠时，把这项设为 `n`，代价是串口监视器可能断。
2. **`usb_connected` 是启发式**：它基于每 1 ms 的 USB SOF，用 3 个 tick 的容差判断；
   light sleep 期间 tick 被暂停，这个字段可能短暂失真，不要拿它当硬事实。
3. **唤醒延迟**：取决于 AP 的 DTIM。本机 AP DTIM=1（beacon 102.4 ms），实测请求
   即时返回；DTIM=10 时最坏约 1 s。对 3 s 轮询的上位机无感。
4. **PSRAM**：8 MB octal PSRAM 在 light sleep 中要保持供电，实际电流会高于官方表；
   用功率计实测，不要直接套 0.93 mA。
5. **SD 卡**：休眠期间保持挂载（卡空闲电流很小）。长时间空闲后首次上传/刷新会多
   几十 ms 的卡唤醒时间，可忽略。
6. **深睡选项**：如果确实要 µA 级 standby，只能改成 deep sleep + 定时/按键唤醒，
   代价是 HTTP 请求无法直接唤醒（客户端会超时）。当前实现刻意不做。

### 12.8 怎么测电流

1. 用 USB 功率计串在 5 V 供电与板子之间（或用可调电源看平均电流）。
2. 用**充电器/只供电线**，避免 USB 主机触发保护项；确认 status 里
   `usb_connected=false` 且 `light_sleep_count` 在持续增长（`usb_guard` 仍可为 true）。
3. 对比三档：刚启动活跃（`state=active`）、空闲 10 s（`state=idle`）、
   面板断电后（`state=sleep`）。
4. 注意刷屏瞬间有约 1 A 脉冲，平均电流要把 30 s 刷新窗口和空闲窗口分开算。

## 13. 上板测试清单

```bash
# 0) 先备份整片（首次碰板必做，见 notes/platform/backup.md）
./tools/backup-factory.sh

# 1) 烧固件并看日志
./tools/epd-server.sh all

# 2) 找设备
./.venv/bin/python host/discover.py
./.venv/bin/python host/epd_client.py status

# 3) 传一张图（Python 版，转换 + 上传一条龙）
./.venv/bin/python host/epd_client.py send images/genshin01.jpg --fit cover

# 4) 看屏幕是否刷新、状态是否正确
curl -s http://<设备IP>/api/v1/status | python3 -m json.tool

# 5) 休眠验收（不用等也可以手动触发）
curl -X POST "http://<设备IP>/api/v1/power?action=sleep"
curl -s http://<设备IP>/api/v1/status | python3 -c \
  "import json,sys; print(json.load(sys.stdin)['power'])"
#   → state=sleep / panel_awake=false / sleep_count+1
# 再发任意请求，应看到 wake_count+1、last_wake 变化，但 panel_awake 仍为 false

# 6) 休眠中传图，确认面板重新上电并刷新
./.venv/bin/python host/epd_client.py upload out/genshin01.bin --name wake-test.bin
#   → 日志：面板重新上电 → 重新初始化面板（从断电休眠唤醒）→ 刷新完成

# 7) Swift 上位机
cd host/EDPHost && ./build_app.sh release run
```

> 用电脑 USB 供电时，`CONFIG_USJ_NO_AUTO_LS_ON_CONNECTION=y` 会阻止自动 light sleep，
> 面板休眠仍照常；要看 `light_sleep_count` 增长，请换充电器/只供电线，或临时把该
> 选项设为 `n`（串口可能掉线，见 §12.7）。

日志里应该依次看到：`SD 卡已挂载` → `图片仓库就绪` → `HTTP 服务已启动` →
`UDP 发现服务已启动` → `DHCP 成功` → 上传时 `开始接收图片` / `已归档` /
`开始刷屏` / `刷新完成`。

### 常见问题

| 现象 | 排查 |
|---|---|
| 上位机找不到设备 | 同一网段？AP 开了客户端隔离？macOS 本地网络权限给了没？UDP 3232 被防火墙拦？ |
| 找到设备但 status 连不上 | `http_port` 是不是 80；用 `curl http://<ip>/` 直接试 |
| 上传 503 `sd_unavailable` | 卡没插好 / 不是 FAT32 / 卡座接触不良；看启动日志的 `SD 卡挂载失败：...` |
| 上传 400 `bad_format` | 传的不是 EPD6BIN 单帧（用 `host/e6_convert.py` 或 Swift 上位机重新生成） |
| 上传 400 `crc_mismatch` | 传输丢字节；重试；检查 WiFi 信号 |
| 上传 503 `commit_failed`，日志 `current 改名失败：errno=17` | FATFS 的 `rename` 不覆盖已存在目标；当前固件已改为“先 `remove` 再 `rename`”，旧固件才会踩到 |
| 屏幕一直不刷 | status 里 `panel.ready`；日志有 `BUSY 超时（90000 ms）` 说明面板排线/供电有问题 |
| 刷完画面方向不对 | 上位机里调「旋转 90°/180°/270°」；面板原生 1200 宽 × 1600 高 |
| 只想省刷新次数 | 把 `main/epd_config.h` 的 `EPD_BOOT_RESTORE` 改成 0 |
| 面板不睡 / 一直 `state=idle` | `display.busy` / `upload.active` 是否卡住；`display_task_pending()` 有积压；看日志有没有 `面板休眠失败` |
| 面板睡了叫不醒 | `wake_count` 有没有涨？`panel.ready` 是否 true？日志有没有 `面板重新上电` |
| `light_sleep_count` 一直是 0 | 插着电脑 USB（保护项生效，`usb_connected=true`）；或某个任务/PM lock 一直不释放（`esp_pm_dump_locks()` 可排查） |
| USB 串口在休眠后消失 | 已知行为：light sleep 期间 USB-Serial-JTAG 不工作，重插/复位恢复；调试时保留 `CONFIG_USJ_NO_AUTO_LS_ON_CONNECTION=y` |
| 休眠后板载蓝色指示灯还在闪 | 这是板载 **IP5306（U24）电源管理 IC** 的充电/电量指示灯，不是 ESP32 GPIO，也不是休眠状态灯。IP5306 充电时当前电量档的 LED 按约 1.5 Hz 闪烁，充满后常亮；用电池时按电量显示、几秒后熄灭。休眠中 ESP32 的 GPIO 输出是冻结的，所以它不可能由固件驱动 |
| 蓝色灯旁边的 U20 是什么 | 仓库里只有面板电源原理图（`docs/ESP32-133C02-IL_schematic.pdf` 实际是 13.3E6 电源页），没有板级原理图，无法从文档确认 U20 的网络；从位置和行为看它属于 USB 输入/电源指示，与 MCU 休眠无关 |
