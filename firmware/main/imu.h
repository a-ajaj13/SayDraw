// imu.h - MPU6050 on I2C (raw readings, the gyro bias is handled in control.c)
#pragma once
#include <stdbool.h>

bool imu_init(void);                               // false = not found (robot still drives, just no /imu/data)
bool imu_read(float gyro[3], float accel[3]);      // gyro in rad/s (raw, bias NOT removed), accel in m/s^2 (gravity included)
