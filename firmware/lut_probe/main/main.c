/*
 * LUT 探测固件 —— 阶段 N：三遍对照（两遍 vs 三遍），图像在固件里生成
 *
 * 版面与 tools/make_chart3.py 完全一致：
 *   网格 6 行 × 8 列，行 = 先验色（0/1/2/3/5/6），列 0-3 与 4-7 用同样的 4 条第 2 遍编辑；
 *   第 3 遍只作用在右半（列 4-7），补一条 K8S8。左半第 3 遍保持 → 同一张照片内可直接对照。
 *
 * 体积策略：三张 960 000 B 的图像在固件里按坐标生成（不打包进 flash），
 *           只把两张 800 B 的波形表（t2/t3）作为资源。上一版把三份载荷都塞进 flash，
 *           app 涨到 3 MB 后上电即挂，因此改为生成式。
 */

#include <stdio.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "card_data.h"

extern const uint8_t img_idx[] asm("_binary_img_idx_bin_start");


#define PIN_SCK    9
#define PIN_MOSI   41
#define PIN_MISO   40
#define PIN_CS_M   18
#define PIN_CS_S   17
#define PIN_RST    6
#define PIN_DC     2
#define PIN_BUSY   7
#define PIN_PWR    45

#define W 1200
#define H 1600
#define ROW_BYTES 600
#define SIDE_BYTES 300
#define IMG_SIZE (W * H / 2)
#define BUF_SIZE 4096

enum {
    CMD_PSR = 0x00, CMD_PWR = 0x01, CMD_POF = 0x02, CMD_PON = 0x04,
    CMD_BTST_N = 0x05, CMD_BTST_P = 0x06, CMD_DTM = 0x10, CMD_DRF = 0x12,
    CMD_LUT = 0x20, CMD_CDI = 0x50, CMD_TCON = 0x60, CMD_TRES = 0x61,
    CMD_AN_TM = 0x74, CMD_AGID = 0x86, CMD_BUCK_BOOST_VDDN = 0xB0,
    CMD_TFT_VCOM_POWER = 0xB1, CMD_EN_BUF = 0xB6, CMD_BOOST_VDDP_EN = 0xB7,
    CMD_CCSET = 0xE0, CMD_PWS = 0xE3, CMD_CMD66 = 0xF0,
};

static const uint8_t PSR_V[2] = {0xDF, 0x69};
static const uint8_t PWR_V[6] = {0x0F, 0x00, 0x28, 0x2C, 0x28, 0x38};
static const uint8_t POF_V[1] = {0x00};
static const uint8_t CDI_V[1] = {0xF7};
static const uint8_t TCON_V[2] = {0x03, 0x03};
static const uint8_t TRES_V[4] = {0x04, 0xB0, 0x03, 0x20};
static const uint8_t CMD66_V[6] = {0x49, 0x55, 0x13, 0x5D, 0x05, 0x10};
static const uint8_t EN_BUF_V[1] = {0x07};
static const uint8_t CCSET_V[1] = {0x01};
static const uint8_t PWS_V[1] = {0x22};
static const uint8_t AN_TM_V[9] = {0xC0, 0x1E, 0x1E, 0xCE, 0xCE, 0xCE, 0x15, 0x15, 0x55};
static const uint8_t AGID_V[1] = {0x10};
static const uint8_t BTST_P_V[2] = {0xE8, 0x28};
static const uint8_t BOOST_VDDP_EN_V[1] = {0x01};
static const uint8_t BTST_N_V[2] = {0xE8, 0x28};
static const uint8_t BUCK_BOOST_VDDN_V[1] = {0x01};
static const uint8_t TFT_VCOM_POWER_V[1] = {0x02};



/* ArUco DICT_4X4_50, id 0..3, 6x6 模块，1 = 白 */
static const uint8_t MARKER_BITS[4][6] = {
    {0x00, 0x16, 0x0A, 0x06, 0x04, 0x00},
    {0x00, 0x00, 0x1E, 0x12, 0x14, 0x00},
    {0x00, 0x06, 0x06, 0x04, 0x1A, 0x00},
    {0x00, 0x12, 0x12, 0x08, 0x0C, 0x00},
};

/* 版面常量（与 make_chart3.py 一致） */
#define QUIET 16
#define MARK  96
#define MX0   (QUIET + 4)
#define MY0   (QUIET + 4)
#define CX0   130
#define CY0   130
#define CX1   (W - 130)
#define CY1   (H - 130)
#define COLS  CARD_COLS
#define ROWS  CARD_ROWS
#define GUT   5
#define CW    ((CX1 - CX0) / COLS)
#define CH    ((CY1 - CY0) / ROWS)


/* 色卡驱动：每格 = (prior, seg, code)，逐段刷新，其余格子保持 */


static spi_device_handle_t s_spi = NULL;
static uint8_t *s_tx = NULL;
static uint8_t *s_rx = NULL;
static uint8_t *s_plane = NULL;    /* H*W 模型坐标 */
static uint8_t *s_packed = NULL;   /* H*(W/2) 发送载荷 */

/* ---------------- 图像生成 ---------------- */
static void fill_rect(uint8_t *p, int x0, int y0, int x1, int y1, uint8_t v)
{
    for (int y = y0; y < y1; y++) {
        if (y < 0 || y >= H) continue;
        int xs = x0 < 0 ? 0 : x0, xe = x1 > W ? W : x1;
        if (xe > xs) memset(p + (size_t)y * W + xs, v, (size_t)(xe - xs));
    }
}

static void draw_marker(uint8_t *p, int mid, int origin_x, int origin_y)
{
    int step = MARK / 6;
    for (int iy = 0; iy < 6; iy++) {
        for (int ix = 0; ix < 6; ix++) {
            int white = (MARKER_BITS[mid][iy] >> (5 - ix)) & 1;
            fill_rect(p, origin_x + ix * step, origin_y + iy * step,
                      origin_x + (ix + 1) * step, origin_y + (iy + 1) * step,
                      white ? 1 : 0);
        }
    }
}

/* pass: 1 = 先验, 2 = 第 2 遍编辑, 3 = 第 3 遍编辑 */
static void build_plane(int pass)
{
    int seg = pass - 2;
    for (int y = 0; y < H; y++) {
        const uint8_t *src = img_idx + (size_t)y * W;
        uint8_t *dst = s_plane + (size_t)y * W;
        for (int x = 0; x < W; x++) {
            uint8_t k = src[x];
            if (pass == 1) dst[x] = card_pal_prior[k];
            else dst[x] = (card_pal_seg[k] == seg) ? card_pal_code[k] : 0;
        }
    }
}

/* 180° 校正 + 4bpp 打包 */
static void pack_180(void)
{
    for (int y = 0; y < H; y++) {
        const uint8_t *src = s_plane + (size_t)(H - 1 - y) * W;
        uint8_t *dst = s_packed + (size_t)y * (W / 2);
        for (int x = 0; x < W; x += 2) {
            int hi = src[W - 1 - x];
            int lo = src[W - 2 - x];
            dst[x / 2] = (uint8_t)((hi << 4) | (lo & 0x0F));
        }
    }
}

/* ---------------- 底层 ---------------- */
static void cs_begin(int mode)
{
    if (mode == 0) { gpio_set_level(PIN_CS_M, 0); gpio_set_level(PIN_CS_S, 0); }
    else if (mode == 1) { gpio_set_level(PIN_CS_M, 0); }
    else { gpio_set_level(PIN_CS_S, 0); }
}

static void cs_end(int mode)
{
    if (mode == 0) { gpio_set_level(PIN_CS_M, 1); gpio_set_level(PIN_CS_S, 1); }
    else if (mode == 1) { gpio_set_level(PIN_CS_M, 1); }
    else { gpio_set_level(PIN_CS_S, 1); }
}

static esp_err_t xfer(const uint8_t *tx, uint8_t *rx, size_t len)
{
    spi_transaction_t t = {0};
    t.length = len * 8;
    t.tx_buffer = tx;
    t.rx_buffer = rx;
    return spi_device_transmit(s_spi, &t);
}

static esp_err_t reg_write(int mode, uint8_t cmd, const uint8_t *data, size_t len)
{
    if (len > BUF_SIZE - 1) return ESP_ERR_INVALID_SIZE;
    gpio_set_level(PIN_DC, 0);
    cs_begin(mode);
    s_tx[0] = cmd;
    esp_err_t err = xfer(s_tx, NULL, 1);
    if (err == ESP_OK && len > 0) {
        gpio_set_level(PIN_DC, 1);
        memcpy(s_tx, data, len);
        err = xfer(s_tx, NULL, len);
    }
    cs_end(mode);
    return err;
}

static esp_err_t wait_busy(int timeout_ms)
{
    int waited = 0;
    while (gpio_get_level(PIN_BUSY) == 0) {
        if (waited >= timeout_ms) return ESP_ERR_TIMEOUT;
        vTaskDelay(pdMS_TO_TICKS(10));
        waited += 10;
    }
    vTaskDelay(pdMS_TO_TICKS(20));
    return ESP_OK;
}

static void reset_panel(void)
{
    vTaskDelay(pdMS_TO_TICKS(30));
    gpio_set_level(PIN_RST, 0);
    vTaskDelay(pdMS_TO_TICKS(30));
    gpio_set_level(PIN_RST, 1);
    vTaskDelay(pdMS_TO_TICKS(30));
}

static esp_err_t panel_setup(void)
{
    reset_panel();
    esp_err_t err = wait_busy(90000);
    if (err != ESP_OK) return err;

    err = reg_write(1, CMD_AN_TM, AN_TM_V, sizeof(AN_TM_V));            if (err) return err;
    err = reg_write(0, CMD_CMD66, CMD66_V, sizeof(CMD66_V));            if (err) return err;
    err = reg_write(0, CMD_PSR, PSR_V, sizeof(PSR_V));                  if (err) return err;
    err = reg_write(0, CMD_CDI, CDI_V, sizeof(CDI_V));                  if (err) return err;
    err = reg_write(0, CMD_TCON, TCON_V, sizeof(TCON_V));               if (err) return err;
    err = reg_write(0, CMD_AGID, AGID_V, sizeof(AGID_V));               if (err) return err;
    err = reg_write(0, CMD_PWS, PWS_V, sizeof(PWS_V));                  if (err) return err;
    err = reg_write(0, CMD_CCSET, CCSET_V, sizeof(CCSET_V));            if (err) return err;
    err = reg_write(0, CMD_TRES, TRES_V, sizeof(TRES_V));               if (err) return err;
    err = reg_write(1, CMD_PWR, PWR_V, sizeof(PWR_V));                  if (err) return err;
    err = reg_write(1, CMD_EN_BUF, EN_BUF_V, sizeof(EN_BUF_V));         if (err) return err;
    err = reg_write(1, CMD_BTST_P, BTST_P_V, sizeof(BTST_P_V));         if (err) return err;
    err = reg_write(1, CMD_BOOST_VDDP_EN, BOOST_VDDP_EN_V, 1);          if (err) return err;
    err = reg_write(1, CMD_BTST_N, BTST_N_V, sizeof(BTST_N_V));         if (err) return err;
    err = reg_write(1, CMD_BUCK_BOOST_VDDN, BUCK_BOOST_VDDN_V, 1);      if (err) return err;
    err = reg_write(1, CMD_TFT_VCOM_POWER, TFT_VCOM_POWER_V, 1);        return err;
}

static esp_err_t send_half(int master)
{
    esp_err_t err;
    gpio_set_level(master ? PIN_CS_M : PIN_CS_S, 0);
    gpio_set_level(PIN_DC, 0);
    s_tx[0] = CMD_DTM;
    err = xfer(s_tx, NULL, 1);
    gpio_set_level(PIN_DC, 1);
    for (int y = 0; y < H && err == ESP_OK; y++) {
        memcpy(s_tx, s_packed + (size_t)y * ROW_BYTES + (master ? 0 : SIDE_BYTES), SIDE_BYTES);
        err = xfer(s_tx, NULL, SIDE_BYTES);
    }
    gpio_set_level(master ? PIN_CS_M : PIN_CS_S, 1);
    return err;
}

static int refresh(int timeout_ms)
{
    gpio_set_level(PIN_DC, 0);
    cs_begin(0); s_tx[0] = CMD_PON; xfer(s_tx, NULL, 1); cs_end(0);
    if (wait_busy(15000) != ESP_OK) printf("[WARN] PON timeout\n");
    vTaskDelay(pdMS_TO_TICKS(30));

    int64_t t0 = esp_timer_get_time();
    uint8_t drf = 0x01;
    reg_write(0, CMD_DRF, &drf, 1);
    esp_err_t err = wait_busy(timeout_ms);
    int64_t t1 = esp_timer_get_time();

    reg_write(0, CMD_POF, POF_V, sizeof(POF_V));
    wait_busy(10000);
    return (err == ESP_OK) ? (int)((t1 - t0) / 1000) : -1;
}

void app_main(void)
{
    printf("\n\n");
    printf("========================================\n");
    printf("=== LUT PROBE N: 2-pass vs 3-pass ===\n");
    printf("=== build %s %s ===\n", __DATE__, __TIME__);
    printf("========================================\n");

    gpio_config_t io = {
        .pin_bit_mask = (1ULL << PIN_RST) | (1ULL << PIN_DC) |
                        (1ULL << PIN_CS_M) | (1ULL << PIN_CS_S) | (1ULL << PIN_PWR),
        .mode = GPIO_MODE_OUTPUT,
    };
    gpio_config(&io);
    gpio_config_t busy = {
        .pin_bit_mask = (1ULL << PIN_BUSY),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    gpio_config(&busy);

    gpio_set_level(PIN_CS_M, 1);
    gpio_set_level(PIN_CS_S, 1);
    gpio_set_level(PIN_DC, 1);
    gpio_set_level(PIN_PWR, 1);
    gpio_set_level(PIN_RST, 1);
    vTaskDelay(pdMS_TO_TICKS(50));

    spi_bus_config_t buscfg = {
        .mosi_io_num = PIN_MOSI, .miso_io_num = PIN_MISO, .sclk_io_num = PIN_SCK,
        .quadwp_io_num = -1, .quadhd_io_num = -1, .max_transfer_sz = BUF_SIZE,
    };
    ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &buscfg, SPI_DMA_CH_AUTO));
    spi_device_interface_config_t devcfg = {
        .clock_speed_hz = 10 * 1000 * 1000, .mode = 0, .spics_io_num = -1, .queue_size = 1,
    };
    ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST, &devcfg, &s_spi));

    s_tx = heap_caps_malloc(BUF_SIZE, MALLOC_CAP_DMA);
    s_rx = heap_caps_malloc(BUF_SIZE, MALLOC_CAP_DMA);
    s_plane = heap_caps_malloc((size_t)H * W, MALLOC_CAP_SPIRAM);
    s_packed = heap_caps_malloc(IMG_SIZE, MALLOC_CAP_SPIRAM);
    if (!s_tx || !s_rx || !s_plane || !s_packed) {
        printf("[ERR] alloc: tx=%p rx=%p plane=%p packed=%p\n", s_tx, s_rx, s_plane, s_packed);
        return;
    }
    printf("[OK] buffers: plane=%u packed=%u\n", (unsigned)(H * W), (unsigned)IMG_SIZE);
    printf("[IMAGE] %s  pal=%dx%d  segs=%d\n", CARD_NAME, CARD_COLS, CARD_ROWS, card_seg_count);

    if (panel_setup() != ESP_OK) { printf("=== ABORT init ===\n"); return; }
    printf("[OK] init (OTP)\n");

    printf("\n--- pass 1 (OTP, PLL 02) ---\n");
    { uint8_t pll = 0x02; reg_write(1, 0x30, &pll, 1); }
    build_plane(1); pack_180();
    esp_err_t err = send_half(1);
    if (err == ESP_OK) err = send_half(0);
    printf("[%s] DTM\n", err == ESP_OK ? "OK" : "ERR");
    printf("[BUSY] pass1 = %d ms\n", refresh(150000));

    uint8_t e9[2] = {0xDF, 0xE9};
    for (int s = 0; s < card_seg_count; s++) {
        uint8_t pll = card_pll[s];
        reg_write(1, 0x30, &pll, 1);
        if (s == 0) {
            reg_write(0, CMD_PSR, e9, 2);
            vTaskDelay(pdMS_TO_TICKS(20));
        }
        err = reg_write(0, CMD_LUT, card_tables[s], 800);
        vTaskDelay(pdMS_TO_TICKS(10));
        build_plane(2 + s); pack_180();
        err = send_half(1);
        if (err == ESP_OK) err = send_half(0);
        int ms = refresh(120000);
        printf("[SEG %d/%d] pll=%d table=%s busy=%d ms\n",
               s, card_seg_count, (int)pll, err == ESP_OK ? "OK" : "ERR", ms);
    }

    printf("\n--- restore OTP ---\n");
    if (panel_setup() == ESP_OK) printf("[OK] re-init, image kept\n");
    printf("=== PROBE END ===\n");
}
