// imu.c - same MPU6050 setup as shapes.c (tested on this robot)
// Axes are the chip's own. With the chip flat and face up, z points up and +gz = turning left,
// which matches ROS base_link. The mounting (x/y direction) goes in the static TF base_link -> imu_link.
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/i2c_master.h"
#include "esp_log.h"
#include "config.h"
#include "imu.h"

#define GYRO_LSB_PER_DPS  65.5f       // +-500 deg/s range
#define ACCEL_LSB_PER_G   16384.0f    // +-2 g range
#define DEG2RAD           0.01745329252f
#define G                 9.80665f

static i2c_master_bus_handle_t bus;
static i2c_master_dev_handle_t mpu;
static bool ok = false;

static esp_err_t wr(uint8_t reg, uint8_t val) { uint8_t b[2] = { reg, val }; return i2c_master_transmit(mpu, b, 2, 20); }
static esp_err_t rd(uint8_t reg, uint8_t *d, size_t n) { return i2c_master_transmit_receive(mpu, &reg, 1, d, n, 20); }

bool imu_init(void)
{
    i2c_master_bus_config_t bc = { .i2c_port = I2C_NUM_0, .sda_io_num = PIN_I2C_SDA, .scl_io_num = PIN_I2C_SCL,
                                   .clk_source = I2C_CLK_SRC_DEFAULT, .glitch_ignore_cnt = 7,
                                   .flags.enable_internal_pullup = true };
    if (i2c_new_master_bus(&bc, &bus) != ESP_OK) return false;
    esp_log_level_set("i2c.master", ESP_LOG_NONE);   // "no answer" during the probe is expected
    int addr = 0;
    if (i2c_master_probe(bus, 0x68, 50) == ESP_OK) addr = 0x68;
    else if (i2c_master_probe(bus, 0x69, 50) == ESP_OK) addr = 0x69;
    esp_log_level_set("i2c.master", ESP_LOG_WARN);
    if (!addr) return false;
    i2c_device_config_t dc = { .dev_addr_length = I2C_ADDR_BIT_LEN_7, .device_address = addr, .scl_speed_hz = 400000 };
    if (i2c_master_bus_add_device(bus, &dc, &mpu) != ESP_OK) return false;
    if (wr(0x6B, 0x01) != ESP_OK) return false;     // wake up, clock from the gyro
    vTaskDelay(pdMS_TO_TICKS(100));
    wr(0x1A, 0x03);                                  // low-pass filter about 44 Hz
    wr(0x19, 0x04);                                  // 200 samples per second
    wr(0x1B, 0x08);                                  // gyro +-500 deg/s
    wr(0x1C, 0x00);                                  // accel +-2 g
    ok = true;
    return true;
}

bool imu_read(float gyro[3], float accel[3])
{
    uint8_t d[14];
    if (!ok || rd(0x3B, d, 14) != ESP_OK) return false;
    for (int i = 0; i < 3; i++) {
        accel[i] = (int16_t)((d[i * 2] << 8) | d[i * 2 + 1]) / ACCEL_LSB_PER_G * G;
        gyro[i]  = (int16_t)((d[8 + i * 2] << 8) | d[8 + i * 2 + 1]) / GYRO_LSB_PER_DPS * DEG2RAD;
    }
    return true;
}
