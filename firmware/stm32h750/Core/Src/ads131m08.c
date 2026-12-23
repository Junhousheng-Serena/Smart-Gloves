#include "ads131m08.h"
#include "spi.h"

enum {
    WORD_BYTES = 3,
    FRAME_BYTES = 10 * WORD_BYTES,
    REG_ID = 0x00,
    REG_CLOCK = 0x03,
    CMD_RESET = 0x0011,
    RESET_ACK = 0xFF28,
    CMD_RREG = 0xA000,
    CMD_WREG = 0x6000,
    CHANNEL_MASK = 0xCE00,
    CLOCK_DEFAULT_RATE = 0x000E,
    CLOCK_EXTREF = 0x0040
};

static HAL_StatusTypeDef transfer(uint16_t command, uint16_t argument,
                                  uint8_t rx[FRAME_BYTES])
{
    uint8_t tx[FRAME_BYTES] = {0};
    tx[0] = (uint8_t)(command >> 8);
    tx[1] = (uint8_t)command;
    tx[3] = (uint8_t)(argument >> 8);
    tx[4] = (uint8_t)argument;

    HAL_GPIO_WritePin(ADS_CS_GPIO_Port, ADS_CS_Pin, GPIO_PIN_RESET);
    HAL_StatusTypeDef status = HAL_SPI_TransmitReceive(&hspi4, tx, rx,
                                                       FRAME_BYTES, 5);
    HAL_GPIO_WritePin(ADS_CS_GPIO_Port, ADS_CS_Pin, GPIO_PIN_SET);
    return status;
}

static HAL_StatusTypeDef read_register(uint8_t address, uint16_t *value)
{
    uint8_t rx[FRAME_BYTES];
    HAL_StatusTypeDef status = transfer(CMD_RREG | ((uint16_t)address << 7), 0, rx);
    if (status != HAL_OK) {
        return status;
    }
    status = transfer(0, 0, rx);
    if (status == HAL_OK) {
        *value = ((uint16_t)rx[0] << 8) | rx[1];
    }
    return status;
}

HAL_StatusTypeDef ADS131M08_Init(bool external_reference)
{
    uint8_t rx[FRAME_BYTES];
    uint16_t value;
    /* Leave XTAL_DIS clear for the board crystal on XTAL1/XTAL2. */
    uint16_t clock = CHANNEL_MASK | CLOCK_DEFAULT_RATE;
    if (external_reference) {
        clock |= CLOCK_EXTREF;
    }

    HAL_GPIO_WritePin(ADS_CS_GPIO_Port, ADS_CS_Pin, GPIO_PIN_SET);
    HAL_Delay(10);
    HAL_StatusTypeDef status = transfer(CMD_RESET, 0, rx);
    if (status != HAL_OK) {
        return status;
    }
    HAL_Delay(10);

    status = transfer(0, 0, rx);
    if (status != HAL_OK) {
        return status;
    }
    if ((((uint16_t)rx[0] << 8) | rx[1]) != RESET_ACK) {
        return HAL_ERROR;
    }

    status = read_register(REG_ID, &value);
    if (status != HAL_OK) {
        return status;
    }
    if ((value & 0xFF00U) != 0x2800U) {
        return HAL_ERROR;
    }

    status = transfer(CMD_WREG | (REG_CLOCK << 7), clock, rx);
    if (status != HAL_OK) {
        return status;
    }
    status = read_register(REG_CLOCK, &value);
    if (status != HAL_OK) {
        return status;
    }
    return value == clock ? HAL_OK : HAL_ERROR;
}

static int32_t decode_channel(const uint8_t rx[FRAME_BYTES], unsigned int channel)
{
    const uint8_t *word = &rx[(channel + 1U) * WORD_BYTES];
    int32_t value = ((int32_t)word[0] << 16) | ((int32_t)word[1] << 8) | word[2];
    return value >= 0x800000 ? value - 0x1000000 : value;
}

HAL_StatusTypeDef ADS131M08_TryRead(ADS131M08_Sample *sample)
{
    if (sample == NULL) {
        return HAL_ERROR;
    }
    if (HAL_GPIO_ReadPin(GPIOE, GPIO_PIN_10) != GPIO_PIN_RESET) {
        return HAL_BUSY;
    }

    uint8_t rx[FRAME_BYTES];
    HAL_StatusTypeDef status = transfer(0, 0, rx);
    if (status != HAL_OK) {
        return status;
    }

    sample->ain1 = decode_channel(rx, 1);
    sample->ain2 = decode_channel(rx, 2);
    sample->ain3 = decode_channel(rx, 3);
    sample->ain6 = decode_channel(rx, 6);
    sample->ain7 = decode_channel(rx, 7);
    return HAL_OK;
}

HAL_StatusTypeDef ADS131M08_ReadStatus(uint16_t *status_word)
{
    if (status_word == NULL) {
        return HAL_ERROR;
    }
    /* The previous command is NULL. Its response is the frame-start STATUS. */
    uint8_t rx[FRAME_BYTES];
    HAL_StatusTypeDef status = transfer(0, 0, rx);
    if (status == HAL_OK) {
        *status_word = ((uint16_t)rx[0] << 8) | rx[1];
    }
    return status;
}

float ADS131M08_ToVolts(int32_t counts, float reference_volts)
{
    return (float)counts * (reference_volts / 8388608.0f);
}
