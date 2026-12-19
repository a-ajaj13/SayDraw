// control.h - the 100 Hz loop: wheel speed control, odometry, IMU sampling, /cmd_vel watchdog
#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    int64_t t_us;          // esp_timer time of this sample
    float x, y, theta;     // wheel odometry pose in the odom frame (m, m, rad), (0, 0, 0) at boot
    float v, w;            // measured body speed (m/s forward, rad/s left)
    bool imu_ok;           // false = no IMU or the last read failed
    float gyro[3];         // rad/s, bias removed
    float accel[3];        // m/s^2, gravity included
} robot_state_t;

void control_start(bool imu_present);      // zeroes the gyro (keep the robot still for 2 s), then starts the loop
void control_set_cmd(float v, float w);    // from /cmd_vel: m/s forward, rad/s left
void control_get_state(robot_state_t *out);
