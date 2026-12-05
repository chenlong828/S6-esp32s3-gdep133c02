/*
 * 全局运行状态：唯一一处“可以被 HTTP 状态接口读、被各任务写”的地方。
 *
 * 所有字段都在 s_lock 保护下读写；对外只给快照，避免调用方拿着指针跨越任务。
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "cJSON.h"
#include "esp_err.h"

#include "epd_config.h"

typedef enum {
    EPD_POWER_ACTIVE = 0, /* 有刷屏/上传任务，或刚有请求 */
    EPD_POWER_IDLE,       /* 空闲，但面板还上着电 */
    EPD_POWER_SLEEP,      /* 面板已断电，芯片可自动 light sleep */
} epd_power_state_t;

typedef struct {
    epd_power_state_t state;
    bool panel_awake;          /* 面板负载开关是否打开（休眠时为 false） */
    bool auto_light_sleep;     /* esp_pm 自动 light sleep 是否已启用 */
    bool wifi_min_modem;       /* Wi-Fi 是否处于 MIN_MODEM 省电 */
    bool usb_guard;            /* Kconfig：USB 连接时禁止自动 light sleep */
    bool usb_connected;        /* 运行时检测到的 USB-Serial-JTAG 连接状态 */
    uint32_t idle_ms;          /* 距最后一次活动的毫秒数（忙时为 0） */
    uint32_t sleep_count;      /* 面板进入断电休眠的次数 */
    uint32_t wake_count;       /* 休眠期间被请求/任务唤醒的次数 */
    uint32_t light_sleep_count;/* 自动 light sleep 进入次数（PM 回调统计） */
    uint32_t light_sleep_ms;   /* 累计 light sleep 时长 */
    char last_wake[32];        /* 最近一次唤醒来源，如 "http /api/v1/status" */
} epd_power_info_t;

typedef struct {
    /* SD */
    bool sd_mounted;
    uint64_t sd_total_bytes;
    uint64_t sd_free_bytes;

    /* 面板 / 任务 3 */
    bool panel_ready;
    bool display_busy;
    uint32_t refresh_count;
    uint32_t last_refresh_ms;
    uint32_t last_refresh_uptime_s;
    int last_display_err;      /* esp_err_t */
    char current_name[EPD_NAME_MAX];
    uint32_t current_crc;
    uint32_t current_saved_at;
    uint32_t current_bytes;

    /* 上传 / 任务 2 */
    bool upload_active;
    uint32_t upload_received;
    uint32_t upload_total;
    uint32_t upload_ok_count;
    uint32_t upload_fail_count;
    uint32_t last_upload_bytes;
    uint32_t last_upload_ms;

    /* 电源 / 休眠（由 power_mgr 周期性写入） */
    epd_power_info_t power;
} epd_state_t;

void epd_state_init(void);

void epd_state_snapshot(epd_state_t *out);

void epd_state_set_sd(bool mounted, uint64_t total, uint64_t free);
void epd_state_set_panel(bool ready);

void epd_state_begin_display(void);
void epd_state_end_display(esp_err_t err, uint32_t duration_ms,
                           const char *name, uint32_t crc, uint32_t saved_at,
                           uint32_t bytes);

void epd_state_upload_begin(uint32_t total);
void epd_state_upload_progress(uint32_t received);
void epd_state_upload_end(bool ok, uint32_t bytes, uint32_t ms);

void epd_state_set_power(const epd_power_info_t *info);

/* 把快照 + 设备静态信息填进 cJSON 对象（状态接口的唯一实现） */
void epd_state_fill_json(cJSON *root);
