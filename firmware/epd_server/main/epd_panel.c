#include "epd_panel.h"

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

#include "esp_log.h"

#include "GDEP133C02.h"

static const char *TAG = "panel";

static SemaphoreHandle_t s_lock;
static bool s_ready;
static bool s_asleep;

esp_err_t epd_panel_init(void)
{
    if (s_lock == NULL) {
        s_lock = xSemaphoreCreateMutex();
        if (s_lock == NULL) {
            return ESP_ERR_NO_MEM;
        }
    }
    return ESP_OK;
}

esp_err_t epd_panel_begin(void)
{
    esp_err_t err = epd_panel_init();
    if (err != ESP_OK) {
        return err;
    }
    if (xSemaphoreTake(s_lock, portMAX_DELAY) != pdTRUE) {
        return ESP_FAIL;
    }
    return ESP_OK;
}

void epd_panel_end(void)
{
    if (s_lock != NULL) {
        xSemaphoreGive(s_lock);
    }
}

bool epd_panel_is_ready(void)
{
    return s_ready;
}

bool epd_panel_is_asleep(void)
{
    return s_asleep;
}

esp_err_t epd_panel_prepare(void)
{
    esp_err_t err;

    if (!s_ready) {
        ESP_LOGI(TAG, "首次初始化面板（建立 SPI2 + 完整上电时序）...");
        err = gdep133c02_init();
    } else {
        ESP_LOGI(TAG, "重新初始化面板%s ...", s_asleep ? "（从断电休眠唤醒）" : "");
        err = gdep133c02_reinit();
    }

    if (err == ESP_OK) {
        s_ready = true;
        s_asleep = false;
    }
    return err;
}

esp_err_t epd_panel_display(const uint8_t *frame)
{
    if (frame == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    return gdep133c02_display(frame);
}

esp_err_t epd_panel_fill(uint8_t color)
{
    return gdep133c02_clear(color);
}

esp_err_t epd_panel_sleep(void)
{
    if (s_asleep) {
        return ESP_OK;
    }
    if (!s_ready) {
        return ESP_OK; /* 从没上过电，没有可断的电源 */
    }

    esp_err_t err = epd_panel_init();
    if (err != ESP_OK) {
        return err;
    }

    /* 非阻塞：正在刷屏（持有面板锁）时让休眠任务下一轮再试 */
    if (xSemaphoreTake(s_lock, 0) != pdTRUE) {
        return ESP_ERR_INVALID_STATE;
    }

    err = gdep133c02_sleep();
    if (err == ESP_OK) {
        s_asleep = true;
    }
    xSemaphoreGive(s_lock);
    return err;
}
