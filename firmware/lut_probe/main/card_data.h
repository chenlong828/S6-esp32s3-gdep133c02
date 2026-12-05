#pragma once
#include <stdint.h>
#define CARD_NAME "P64C"
#define CARD_COLS 8
#define CARD_ROWS 8
#define CARD_SEG_COUNT 23
extern const int card_seg_count;
extern const int card_cols;
extern const int card_rows;
extern const uint8_t card_tables[CARD_SEG_COUNT][800];
extern const uint8_t card_pll[CARD_SEG_COUNT];
extern const uint8_t card_prior[CARD_ROWS*CARD_COLS];
extern const uint8_t card_planes[CARD_SEG_COUNT][CARD_ROWS*CARD_COLS];
extern const uint8_t card_pal_prior[CARD_ROWS*CARD_COLS];
extern const uint8_t card_pal_seg[CARD_ROWS*CARD_COLS];
extern const uint8_t card_pal_code[CARD_ROWS*CARD_COLS];
