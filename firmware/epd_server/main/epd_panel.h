/*
 * 面板高层封装：把「首次初始化 / 重新初始化 / 断电休眠 / 从休眠唤醒」收在一处。
 *
 * 厂家 13.3" 示例与 e6_epd 的多帧轮播都是：第一帧前走一次完整 init，
 * 之后每帧前再跑一次 initEPD()（复位 + 整套命令），然后 DTM → DRF。
 *
 * 线程约束：
 *   - 刷屏任务用 epd_panel_begin() / epd_panel_end() 包住 prepare + display，
 *     期间休眠任务拿不到面板锁，不会在刷屏中途断电；
 *   - epd_panel_sleep() 用 try-lock，刷屏/上传期间直接返回 ESP_ERR_INVALID_STATE；
 *   - prepare/display/fill 本身不加锁，调用方必须持有 begin/end。
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"

/* 创建面板互斥锁；display_task_start() 会先调用一次 */
esp_err_t epd_panel_init(void);

/* 刷屏期间包住 prepare + display/fill：串行化面板操作 */
esp_err_t epd_panel_begin(void);
void epd_panel_end(void);

/* 第一次调用做完整初始化；面板休眠过则先上电，之后每次做面板重新初始化 */
esp_err_t epd_panel_prepare(void);

/* 把 960 000 字节的一帧推给面板并触发刷新（阻塞到 POF 完成，约 30 s） */
esp_err_t epd_panel_display(const uint8_t *frame);

/* 整屏刷成单色，用于硬件自检（color 取 GDEP133C02_* 宏） */
esp_err_t epd_panel_fill(uint8_t color);

/* 面板断电休眠（POF + PWR 低）；画面由电子纸保持 */
esp_err_t epd_panel_sleep(void);

bool epd_panel_is_ready(void);   /* 是否成功初始化过 */
bool epd_panel_is_asleep(void);  /* 当前是否处于断电休眠 */
