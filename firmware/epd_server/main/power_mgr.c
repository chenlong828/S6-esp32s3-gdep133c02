/*
 * 电源管理 / 空闲休眠任务
 *
 * 实现说明：
 *   - esp_pm 负责「自动 light sleep」：所有任务阻塞、下一个定时器还没到时，
 *     IDLE 任务让芯片睡下去；Wi-Fi 按 DTIM 自动醒来收包，所以 HTTP 请求、
 *     UDP 发现包、ICMP ping 都能把系统叫醒，不需要任何唤醒中断。
 *   - 本任务只负责「让系统具备睡的条件」：刷屏/上传期间用 PM lock 禁止睡眠，
 *     空闲后切 Wi-Fi 省电模式，超时后把面板断电。
 *   - 统计 light sleep 次数/时长用的是 esp_pm 的 enter/exit 回调（仅用于状态展示）。
 */

#include "power_mgr.h"

#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

#include "esp_log.h"
#include "esp_pm.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "sdkconfig.h"

#if CONFIG_USJ_ENABLE_USB_SERIAL_JTAG
#include "driver/usb_serial_jtag.h"
#endif

#include "display_task.h"
#include "epd_config.h"
#include "epd_panel.h"
#include "epd_state.h"
#include "wifi_sta.h"

static const char *TAG = "power";

#if EPD_POWER_MGR_ENABLE

static SemaphoreHandle_t s_lock;
static esp_pm_lock_handle_t s_no_ls;
static bool s_started;
static int s_busy;
static int64_t s_last_activity_us;
static uint32_t s_sleep_count;
static uint32_t s_wake_count;
static bool s_wake_counted;
static bool s_wifi_min_modem;
static bool s_ls_enabled;
static char s_last_wake[32] = "";

/* light sleep 统计：enter/exit 回调在 IDLE 任务上下文，只做计数 */
static volatile uint32_t s_ls_entries;
static volatile uint64_t s_ls_total_us;
static portMUX_TYPE s_ls_mux = portMUX_INITIALIZER_UNLOCKED;

#if CONFIG_PM_LIGHT_SLEEP_CALLBACKS
static esp_err_t pm_enter_cb(int64_t sleep_time_us, void *arg)
{
    (void)sleep_time_us;
    (void)arg;
    portENTER_CRITICAL(&s_ls_mux);
    s_ls_entries++;
    portEXIT_CRITICAL(&s_ls_mux);
    return ESP_OK;
}

static esp_err_t pm_exit_cb(int64_t sleep_time_us, void *arg)
{
    (void)arg;
    if (sleep_time_us > 0) {
        portENTER_CRITICAL(&s_ls_mux);
        s_ls_total_us += (uint64_t)sleep_time_us;
        portEXIT_CRITICAL(&s_ls_mux);
    }
    return ESP_OK;
}
#endif

static bool usb_connected(void)
{
#if CONFIG_USJ_ENABLE_USB_SERIAL_JTAG
    return usb_serial_jtag_is_connected();
#else
    return false;
#endif
}

static bool usb_guard_enabled(void)
{
#if defined(CONFIG_USJ_NO_AUTO_LS_ON_CONNECTION) && CONFIG_USJ_NO_AUTO_LS_ON_CONNECTION
    return true;
#else
    return false;
#endif
}

/* 是否真的在忙：本地计数 + 状态快照 + 队列，任何一处为真都不许睡面板 */
static bool is_busy(void)
{
    bool own = false;

    if (s_lock != NULL) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        own = (s_busy > 0);
        xSemaphoreGive(s_lock);
    }
    if (own) {
        return true;
    }

    epd_state_t st;
    epd_state_snapshot(&st);
    if (st.display_busy || st.upload_active) {
        return true;
    }

    return display_task_pending();
}

static void set_wifi_ps(bool min_modem)
{
    if (s_wifi_min_modem == min_modem) {
        return;
    }
    if (!wifi_sta_is_connected()) {
        return; /* 没连上时切了也没意义，等下一轮 */
    }

    esp_err_t err = esp_wifi_set_ps(min_modem ? WIFI_PS_MIN_MODEM : WIFI_PS_NONE);
    if (err == ESP_OK) {
        s_wifi_min_modem = min_modem;
        ESP_LOGI(TAG, "Wi-Fi 省电：%s", min_modem ? "MIN_MODEM（允许 light sleep）"
                                                  : "NONE（传输优先）");
    } else {
        ESP_LOGW(TAG, "esp_wifi_set_ps 失败：%s", esp_err_to_name(err));
    }
}

static void build_info(epd_power_info_t *info)
{
    memset(info, 0, sizeof(*info));

    const bool busy = is_busy();
    const int64_t now = esp_timer_get_time();

    xSemaphoreTake(s_lock, portMAX_DELAY);
    const int64_t idle_us = busy ? 0 : (now - s_last_activity_us);
    info->sleep_count = s_sleep_count;
    info->wake_count = s_wake_count;
    strlcpy(info->last_wake, s_last_wake, sizeof(info->last_wake));
    xSemaphoreGive(s_lock);

    if (idle_us > 0) {
        info->idle_ms = (uint32_t)(idle_us / 1000);
    }

    info->auto_light_sleep = s_ls_enabled;
    info->wifi_min_modem = s_wifi_min_modem;
    info->usb_guard = usb_guard_enabled();
    info->usb_connected = usb_connected();
    info->panel_awake = epd_panel_is_ready() && !epd_panel_is_asleep();

    portENTER_CRITICAL(&s_ls_mux);
    info->light_sleep_count = s_ls_entries;
    const uint64_t ls_us = s_ls_total_us;
    portEXIT_CRITICAL(&s_ls_mux);
    info->light_sleep_ms = (uint32_t)(ls_us / 1000);

    if (busy || info->idle_ms < EPD_WIFI_PS_IDLE_MS) {
        info->state = EPD_POWER_ACTIVE;
    } else if (epd_panel_is_asleep()) {
        info->state = EPD_POWER_SLEEP;
    } else {
        info->state = EPD_POWER_IDLE;
    }
}

static void publish(void)
{
    epd_power_info_t info;
    build_info(&info);
    epd_state_set_power(&info);
}

static void power_tick(void)
{
    const bool busy = is_busy();
    const int64_t now = esp_timer_get_time();

    xSemaphoreTake(s_lock, portMAX_DELAY);
    if (busy) {
        s_last_activity_us = now; /* 忙的时候空闲计时不前进 */
    }
    int64_t idle_us = now - s_last_activity_us;
    xSemaphoreGive(s_lock);

    if (idle_us < 0) {
        idle_us = 0;
    }

    if (busy) {
        set_wifi_ps(false);
    } else if (idle_us >= (int64_t)EPD_WIFI_PS_IDLE_MS * 1000) {
        set_wifi_ps(true);
    }

    if (!busy && idle_us >= (int64_t)EPD_PANEL_SLEEP_MS * 1000 &&
        epd_panel_is_ready() && !epd_panel_is_asleep()) {
        esp_err_t err = power_mgr_force_sleep();
        if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) {
            ESP_LOGW(TAG, "面板休眠失败：%s", esp_err_to_name(err));
        }
    }

    publish();
}

static void power_task(void *arg)
{
    (void)arg;
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(EPD_POWER_TASK_PERIOD_MS));
        power_tick();
    }
}

esp_err_t power_mgr_start(void)
{
    if (s_started) {
        return ESP_OK;
    }

    s_lock = xSemaphoreCreateMutex();
    if (s_lock == NULL) {
        return ESP_ERR_NO_MEM;
    }

    esp_pm_config_t pm = {
        .max_freq_mhz = EPD_PM_MAX_FREQ_MHZ,
        .min_freq_mhz = EPD_PM_MIN_FREQ_MHZ,
        .light_sleep_enable = true,
    };
    esp_err_t err = esp_pm_configure(&pm);
    if (err == ESP_OK) {
        s_ls_enabled = true;
    } else {
        ESP_LOGW(TAG, "esp_pm_configure 失败（%s），降级为只跑 modem sleep",
                 esp_err_to_name(err));
    }

    err = esp_pm_lock_create(ESP_PM_NO_LIGHT_SLEEP, 0, "epd_busy", &s_no_ls);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "创建 PM lock 失败：%s（刷屏期间不阻止 light sleep）",
                 esp_err_to_name(err));
        s_no_ls = NULL;
    }

#if CONFIG_PM_LIGHT_SLEEP_CALLBACKS
    if (s_ls_enabled) {
        esp_pm_sleep_cbs_register_config_t cbs = {
            .enter_cb = pm_enter_cb,
            .exit_cb = pm_exit_cb,
            .enter_cb_prior = 1,
            .exit_cb_prior = 1,
        };
        err = esp_pm_light_sleep_register_cbs(&cbs);
        if (err != ESP_OK) {
            ESP_LOGW(TAG, "注册 light sleep 回调失败：%s", esp_err_to_name(err));
        }
    }
#endif

    s_last_activity_us = esp_timer_get_time();
    s_started = true;

    BaseType_t ok = xTaskCreate(power_task, "epd_power", EPD_POWER_TASK_STACK,
                                NULL, EPD_POWER_TASK_PRIO, NULL);
    if (ok != pdPASS) {
        s_started = false;
        return ESP_ERR_NO_MEM;
    }

    ESP_LOGI(TAG, "休眠任务启动：空闲 %u ms 起 modem sleep，%u ms 关面板；自动 light sleep=%s%s",
             (unsigned)EPD_WIFI_PS_IDLE_MS, (unsigned)EPD_PANEL_SLEEP_MS,
             s_ls_enabled ? "开" : "关",
             usb_guard_enabled() ? "（USB 连接时不睡）" : "");
    publish();
    return ESP_OK;
}

void power_mgr_note_activity(const char *reason)
{
    if (!s_started) {
        return;
    }

    const int64_t now = esp_timer_get_time();
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_last_activity_us = now;
    if (reason != NULL && epd_panel_is_asleep() && !s_wake_counted) {
        s_wake_counted = true;
        s_wake_count++;
        strlcpy(s_last_wake, reason, sizeof(s_last_wake));
        ESP_LOGI(TAG, "休眠中被唤醒：%s", reason);
    }
    xSemaphoreGive(s_lock);

    /* 让本次 HTTP 响应的 power 字段立刻反映这次活动，而不是等下一个 tick */
    publish();
}

void power_mgr_busy_enter(const char *reason)
{
    if (!s_started) {
        return;
    }

    xSemaphoreTake(s_lock, portMAX_DELAY);
    const int was = s_busy;
    s_busy++;
    s_last_activity_us = esp_timer_get_time();
    xSemaphoreGive(s_lock);

    if (was == 0) {
        if (s_no_ls != NULL) {
            esp_err_t err = esp_pm_lock_acquire(s_no_ls);
            if (err != ESP_OK) {
                ESP_LOGW(TAG, "获取 NO_LIGHT_SLEEP 失败：%s", esp_err_to_name(err));
            }
        }
        set_wifi_ps(false);
        ESP_LOGI(TAG, "进入忙碌：%s（禁止 light sleep）", reason ? reason : "-");
    }
    publish();
}

void power_mgr_busy_exit(const char *reason)
{
    if (!s_started) {
        return;
    }

    xSemaphoreTake(s_lock, portMAX_DELAY);
    if (s_busy > 0) {
        s_busy--;
    }
    const int now = s_busy;
    s_last_activity_us = esp_timer_get_time();
    xSemaphoreGive(s_lock);

    if (now == 0) {
        if (s_no_ls != NULL) {
            esp_err_t err = esp_pm_lock_release(s_no_ls);
            if (err != ESP_OK) {
                ESP_LOGW(TAG, "释放 NO_LIGHT_SLEEP 失败：%s", esp_err_to_name(err));
            }
        }
        ESP_LOGI(TAG, "忙碌结束：%s，%u s 后允许 Wi-Fi 省电",
                 reason ? reason : "-", (unsigned)(EPD_WIFI_PS_IDLE_MS / 1000));
    }
    publish();
}

esp_err_t power_mgr_force_sleep(void)
{
    if (!s_started) {
        return ESP_ERR_INVALID_STATE;
    }
    if (is_busy()) {
        return ESP_ERR_INVALID_STATE;
    }
    if (!epd_panel_is_ready() || epd_panel_is_asleep()) {
        return ESP_OK;
    }

    esp_err_t err = epd_panel_sleep();
    if (err == ESP_OK) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_sleep_count++;
        s_wake_counted = false;
        const uint32_t count = s_sleep_count;
        xSemaphoreGive(s_lock);
        ESP_LOGI(TAG, "面板已断电休眠（第 %u 次）", (unsigned)count);
    }
    publish();
    return err;
}

#else /* EPD_POWER_MGR_ENABLE */

esp_err_t power_mgr_start(void)
{
    ESP_LOGW(TAG, "EPD_POWER_MGR_ENABLE=0，空闲休眠未启用");
    return ESP_OK;
}

void power_mgr_note_activity(const char *reason) { (void)reason; }
void power_mgr_busy_enter(const char *reason) { (void)reason; }
void power_mgr_busy_exit(const char *reason) { (void)reason; }

esp_err_t power_mgr_force_sleep(void)
{
    return ESP_ERR_NOT_SUPPORTED;
}

#endif /* EPD_POWER_MGR_ENABLE */
