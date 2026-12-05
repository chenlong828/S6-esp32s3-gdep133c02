/*
 * 电源管理 / 空闲休眠任务
 *
 * 设计要点（详见 firmware/epd_server/README.md §12）：
 *   - 真正让芯片睡下去的是 esp_pm 的「自动 light sleep」：系统空闲时由 IDLE
 *     任务决定进入，Wi-Fi 驱动按 DTIM 自动醒来收包。本模块不调用
 *     esp_light_sleep_start()，否则会破坏 Wi-Fi 关联与 beacon 同步。
 *   - 本模块的休眠任务只做三件事：
 *       1) 空闲 5 s 后把 Wi-Fi 从 PS_NONE 切到 MIN_MODEM；
 *       2) 空闲 60 s 后把面板 POF + PWR 断电；
 *       3) 刷屏 / 上传期间持有 ESP_PM_NO_LIGHT_SLEEP，避免时序被打断。
 *   - 任何 HTTP 请求、UDP 发现包都会调用 power_mgr_note_activity()：
 *     芯片本身由 Wi-Fi 自动唤醒，这里只负责重置空闲计时与统计。
 */
#pragma once

#include <stdbool.h>

#include "esp_err.h"

/* 配置 esp_pm + 创建休眠任务；在所有网络服务启动之后调用 */
esp_err_t power_mgr_start(void);

/* 外部活动：HTTP 任意请求、UDP 发现包等；reason 会记进 last_wake */
void power_mgr_note_activity(const char *reason);

/* 长时间任务（刷屏 / 上传）前后成对调用：禁止 light sleep + Wi-Fi 不省电 */
void power_mgr_busy_enter(const char *reason);
void power_mgr_busy_exit(const char *reason);

/* 调试接口：立刻让面板断电（正在刷屏/上传时返回 ESP_ERR_INVALID_STATE） */
esp_err_t power_mgr_force_sleep(void);
