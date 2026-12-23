#ifndef MMC5983MA_H
#define MMC5983MA_H

#include "main.h"

typedef struct {
    uint32_t x;
    uint32_t y;
    uint32_t z;
} MMC5983MA_Raw;

typedef struct {
    const char *stage;
    uint8_t product_id;
} MMC5983MA_InitInfo;

/* Call after GPIO and SPI3 initialization, from main-loop context. */
HAL_StatusTypeDef MMC5983MA_Init(MMC5983MA_InitInfo *info);
/* Nonblocking single conversion; TryRead returns HAL_BUSY until ready. */
HAL_StatusTypeDef MMC5983MA_StartMeasurement(void);
HAL_StatusTypeDef MMC5983MA_TryRead(MMC5983MA_Raw *sample);
/* Blocking compatibility API. Output is updated only on success. */
HAL_StatusTypeDef MMC5983MA_ReadRaw(MMC5983MA_Raw *sample);
float MMC5983MA_RawToMicrotesla(uint32_t raw);

#endif
