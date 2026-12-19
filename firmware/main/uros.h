// uros.h - the micro-ROS node "saydraw_esp32"
//   subscribes  /cmd_vel   geometry_msgs/Twist   (best effort)  -> control_set_cmd
//               /pen       std_msgs/Bool         (reliable)     -> pen_set (true = down)
//   publishes   /odom      nav_msgs/Odometry     (reliable, 25 Hz)  wheel odometry, no TF
//               /imu/data  sensor_msgs/Imu       (best effort, 50 Hz)  gyro + accel, no orientation
#pragma once
#include <stdbool.h>

void uros_start(void);
bool uros_connected(void);
