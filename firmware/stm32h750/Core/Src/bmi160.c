#include "bmi160.h"
#include "spi.h"
#include <string.h>

/* Register definitions verified against Bosch BST-BMI160-DS000-09.
 * SPI activation sequence also follows Bosch BMI160_SensorAPI.
 * https://github.com/boschsensortec/BMI160_SensorAPI */
enum {
    REG_CHIP_ID = 0x00, REG_ERROR = 0x02, REG_PMU = 0x03,
    REG_GYRO_DATA = 0x0C, REG_STATUS = 0x1B,
    REG_ACC_CONF = 0x40, REG_ACC_RANGE = 0x41,
    REG_GYR_CONF = 0x42, REG_GYR_RANGE = 0x43,
    REG_COMMAND = 0x7E, REG_SPI_ACTIVATE = 0x7F
};

static uint8_t initialized[BMI160_DEVICE_COUNT];
static GPIO_TypeDef * const cs_ports[BMI160_DEVICE_COUNT] = {
    IMU_CS0_GPIO_Port, IMU_CS4_GPIO_Port, IMU_CS5_GPIO_Port
};
static const uint16_t cs_pins[BMI160_DEVICE_COUNT] = {
    IMU_CS0_Pin, IMU_CS4_Pin, IMU_CS5_Pin
};
static int valid_device(BMI160_Device device)
{
    return (unsigned)device < BMI160_DEVICE_COUNT;
}

static HAL_StatusTypeDef read_regs(BMI160_Device device, uint8_t address, uint8_t *data, uint16_t count)
{
    uint8_t tx[13] = {0}, rx[13];
    HAL_StatusTypeDef result;
    if (data == NULL || count == 0 || count > 12) return HAL_ERROR;
    tx[0] = address | 0x80U;
    HAL_GPIO_WritePin(cs_ports[device], cs_pins[device], GPIO_PIN_RESET);
    /* One command byte then data; BMI160 has no extra SPI dummy data byte. */
    result = HAL_SPI_TransmitReceive(&hspi1, tx, rx, count + 1U, 10);
    HAL_GPIO_WritePin(cs_ports[device], cs_pins[device], GPIO_PIN_SET);
    if (result == HAL_OK) memcpy(data, &rx[1], count);
    return result;
}

static HAL_StatusTypeDef write_reg(BMI160_Device device, uint8_t address, uint8_t value)
{
    uint8_t tx[2] = {address & 0x7FU, value}, rx[2];
    HAL_StatusTypeDef result;
    HAL_GPIO_WritePin(cs_ports[device], cs_pins[device], GPIO_PIN_RESET);
    result = HAL_SPI_TransmitReceive(&hspi1, tx, rx, 2, 10);
    HAL_GPIO_WritePin(cs_ports[device], cs_pins[device], GPIO_PIN_SET);
    /* >=450 us between writes while suspended; 1 ms also covers normal mode. */
    HAL_Delay(1);
    return result;
}

HAL_StatusTypeDef BMI160_GetDiagnostics(BMI160_Device device, BMI160_Diagnostics *diag)
{
    uint8_t data[4];
    HAL_StatusTypeDef result;
    if (!valid_device(device) || diag == NULL) return HAL_ERROR;
    memset(diag, 0, sizeof(*diag));
    result = read_regs(device, REG_CHIP_ID, &diag->chip_id, 1);
    if (result != HAL_OK) return result;
    result = read_regs(device, REG_ERROR, data, 2);
    if (result != HAL_OK) return result;
    diag->error_reg = data[0];
    diag->pmu_status = data[1];
    result = read_regs(device, REG_ACC_CONF, data, 4);
    if (result != HAL_OK) return result;
    diag->acc_conf = data[0]; diag->acc_range = data[1];
    diag->gyr_conf = data[2]; diag->gyr_range = data[3];
    return HAL_OK;
}

HAL_StatusTypeDef BMI160_Init(BMI160_Device device)
{
    uint8_t value;
    BMI160_Diagnostics diag;
    HAL_StatusTypeDef result;
    if (!valid_device(device)) return HAL_ERROR;
    initialized[device] = 0;
    HAL_GPIO_WritePin(cs_ports[device], cs_pins[device], GPIO_PIN_SET);
    HAL_Delay(20);
    result = read_regs(device, REG_SPI_ACTIVATE, &value, 1);
    if (result != HAL_OK) return result;
    HAL_Delay(1);
    result = read_regs(device, REG_CHIP_ID, &value, 1);
    if (result != HAL_OK) return result;
    if (value != 0xD1U) return HAL_ERROR;
    result = write_reg(device, REG_COMMAND, 0xB6); /* Soft reset. */
    if (result != HAL_OK) return result;
    HAL_Delay(20);
    result = read_regs(device, REG_SPI_ACTIVATE, &value, 1);
    if (result != HAL_OK) return result;
    HAL_Delay(1);

    result = write_reg(device, REG_ACC_CONF, 0x28); /* 100 Hz, normal bandwidth. */
    if (result != HAL_OK) return result;
    result = write_reg(device, REG_ACC_RANGE, 0x05); /* +/-4 g. */
    if (result != HAL_OK) return result;
    result = write_reg(device, REG_GYR_CONF, 0x28); /* 100 Hz, normal bandwidth. */
    if (result != HAL_OK) return result;
    result = write_reg(device, REG_GYR_RANGE, 0x02); /* +/-500 degrees/s. */
    if (result != HAL_OK) return result;
    result = write_reg(device, REG_COMMAND, 0x11); /* Accelerometer normal. */
    if (result != HAL_OK) return result;
    HAL_Delay(10);
    result = write_reg(device, REG_COMMAND, 0x15); /* Gyroscope normal. */
    if (result != HAL_OK) return result;
    HAL_Delay(100);
    result = BMI160_GetDiagnostics(device, &diag);
    if (result != HAL_OK) return result;
    if (diag.chip_id != 0xD1 || (diag.pmu_status & 0x3C) != 0x14 ||
        diag.error_reg != 0 || diag.acc_conf != 0x28 || diag.acc_range != 0x05 ||
        diag.gyr_conf != 0x28 || diag.gyr_range != 0x02) return HAL_ERROR;
    initialized[device] = 1;
    return HAL_OK;
}

static int16_t signed_le16(const uint8_t *bytes)
{
    uint16_t value = (uint16_t)bytes[0] | ((uint16_t)bytes[1] << 8);
    return (int16_t)((value & 0x8000U) ? (int32_t)value - 65536L : value);
}

HAL_StatusTypeDef BMI160_TryRead(BMI160_Device device, BMI160_Sample *sample)
{
    uint8_t ready, data[12];
    HAL_StatusTypeDef result;
    if (!valid_device(device) || !initialized[device] || sample == NULL) return HAL_ERROR;
    result = read_regs(device, REG_STATUS, &ready, 1);
    if (result != HAL_OK) return result;
    if ((ready & 0xC0U) != 0xC0U) return HAL_BUSY;
    result = read_regs(device, REG_GYRO_DATA, data, sizeof(data));
    if (result != HAL_OK) return result;
    sample->timestamp_ms = HAL_GetTick();
    sample->gx = signed_le16(&data[0]);
    sample->gy = signed_le16(&data[2]);
    sample->gz = signed_le16(&data[4]);
    sample->ax = signed_le16(&data[6]);
    sample->ay = signed_le16(&data[8]);
    sample->az = signed_le16(&data[10]);
    return HAL_OK;
}
