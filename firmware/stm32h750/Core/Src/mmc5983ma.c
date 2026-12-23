#include "mmc5983ma.h"
#include "spi.h"

enum {
    REG_X_OUT = 0x00,
    REG_STATUS = 0x08,
    REG_CONTROL0 = 0x09,
    REG_CONTROL1 = 0x0A,
    REG_PRODUCT_ID = 0x2F,
    PRODUCT_ID = 0x30,
    SPI_READ = 0x80,
    STATUS_MAG_DONE = 0x01,
    CONTROL0_TRIGGER_MAG = 0x01,
    CONTROL0_AUTO_SR = 0x20,
    CONTROL1_SOFT_RESET = 0x80,
    SPI_TIMEOUT_MS = 5,
    MEAS_TIMEOUT_MS = 25
};

static uint8_t measuring;
static uint32_t measurement_start;

static HAL_StatusTypeDef transfer(uint8_t *tx, uint8_t *rx, uint16_t size)
{
    HAL_GPIO_WritePin(B_CS4_GPIO_Port, B_CS4_Pin, GPIO_PIN_RESET);
    HAL_StatusTypeDef status = HAL_SPI_TransmitReceive(&hspi3, tx, rx, size,
                                                      SPI_TIMEOUT_MS);
    HAL_GPIO_WritePin(B_CS4_GPIO_Port, B_CS4_Pin, GPIO_PIN_SET);
    return status;
}

static HAL_StatusTypeDef write_register(uint8_t reg, uint8_t value)
{
    uint8_t tx[2] = {reg, value};
    uint8_t rx[2];
    return transfer(tx, rx, sizeof(tx));
}

static HAL_StatusTypeDef read_register(uint8_t reg, uint8_t *value)
{
    uint8_t tx[2] = {SPI_READ | reg, 0};
    uint8_t rx[2];
    HAL_StatusTypeDef status = transfer(tx, rx, sizeof(tx));
    if (status == HAL_OK) {
        *value = rx[1];
    }
    return status;
}

HAL_StatusTypeDef MMC5983MA_Init(MMC5983MA_InitInfo *info)
{
    if (info == NULL) {
        return HAL_ERROR;
    }
    measuring = 0;
    info->stage = "SPI_ID";
    info->product_id = 0;
    HAL_GPIO_WritePin(B_CS4_GPIO_Port, B_CS4_Pin, GPIO_PIN_SET);
    HAL_Delay(20);

    HAL_StatusTypeDef status = read_register(REG_PRODUCT_ID, &info->product_id);
    if (status != HAL_OK) {
        return status;
    }
    if (info->product_id != PRODUCT_ID) {
        info->stage = "BAD_ID";
        return HAL_ERROR;
    }

    info->stage = "SPI_RESET";
    status = write_register(REG_CONTROL1, CONTROL1_SOFT_RESET);
    if (status == HAL_OK) {
        HAL_Delay(20);
    }
    return status;
}

HAL_StatusTypeDef MMC5983MA_StartMeasurement(void)
{
    if (measuring) return HAL_BUSY;
    HAL_StatusTypeDef status = write_register(REG_STATUS, STATUS_MAG_DONE);
    if (status != HAL_OK) return status;
    status = write_register(REG_CONTROL0, CONTROL0_AUTO_SR | CONTROL0_TRIGGER_MAG);
    if (status == HAL_OK) {
        measuring = 1;
        measurement_start = HAL_GetTick();
    }
    return status;
}

HAL_StatusTypeDef MMC5983MA_TryRead(MMC5983MA_Raw *sample)
{
    if (sample == NULL || !measuring) return HAL_ERROR;
    uint8_t flags;
    HAL_StatusTypeDef status = read_register(REG_STATUS, &flags);
    if (status != HAL_OK) {
        measuring = 0;
        return status;
    }
    if (!(flags & STATUS_MAG_DONE)) {
        if (HAL_GetTick() - measurement_start < MEAS_TIMEOUT_MS) return HAL_BUSY;
        measuring = 0;
        return HAL_TIMEOUT;
    }
    measuring = 0;
    uint8_t tx[8] = {SPI_READ | REG_X_OUT};
    uint8_t rx[8];
    status = transfer(tx, rx, sizeof(tx));
    if (status == HAL_OK) {
        sample->x = ((uint32_t)rx[1] << 10) | ((uint32_t)rx[2] << 2) | (rx[7] >> 6);
        sample->y = ((uint32_t)rx[3] << 10) | ((uint32_t)rx[4] << 2) | ((rx[7] >> 4) & 3U);
        sample->z = ((uint32_t)rx[5] << 10) | ((uint32_t)rx[6] << 2) | ((rx[7] >> 2) & 3U);
    }
    return status;
}

HAL_StatusTypeDef MMC5983MA_ReadRaw(MMC5983MA_Raw *sample)
{
    if (sample == NULL) return HAL_ERROR;
    HAL_StatusTypeDef status = MMC5983MA_StartMeasurement();
    if (status != HAL_OK) return status;
    do {
        status = MMC5983MA_TryRead(sample);
        if (status == HAL_BUSY) HAL_Delay(1);
    } while (status == HAL_BUSY);
    return status;
}

float MMC5983MA_RawToMicrotesla(uint32_t raw)
{
    return ((float)raw - 131072.0f) * (100.0f / 16384.0f);
}
