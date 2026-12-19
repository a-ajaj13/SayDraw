// config.h - every pin and number of the robot in one place.
// Wi-Fi and the agent IP are NOT here: they are set in menuconfig -> micro-ROS Settings.
#pragma once

// ---------------------------------------------------------------- pins (wiring sheet v3, same as ~/esp/shapes)
#define PIN_L_IN1      25      // motor driver, left motor
#define PIN_L_IN2      26
#define PIN_R_IN1      27      // motor driver, right motor
#define PIN_R_IN2      19
#define PIN_ENC_LA     34      // input-only pins: no internal pull-ups, the encoder board has its own
#define PIN_ENC_LB     35
#define PIN_ENC_RA     33
#define PIN_ENC_RB     23
#define PIN_SERVO      18
#define PIN_I2C_SDA    21      // MPU6050
#define PIN_I2C_SCL    22
#define PIN_STATUS_LED 2       // on-board LED of most ESP32 dev boards; -1 = none
// battery: GPIO32 = ADC1 channel 4 (ADC2 doesn't work while Wi-Fi is on)

// ---------------------------------------------------------------- robot geometry (from shapes' saydraw_config.h)
#define WHEEL_DIAMETER_M  0.0668f   // measured tyre diameter
#define TRACK_WIDTH_M     0.200f    // distance between the two wheel contact points
#define COUNTS_PER_TURN   2024.0f   // encoder counts per wheel turn (4 edges per pulse)
#define ENC_L_SIGN        (-1)      // so that driving forward counts up on both wheels
#define ENC_R_SIGN        (+1)
#define M_PER_COUNT       (3.14159265f * WHEEL_DIAMETER_M / COUNTS_PER_TURN)

// ---------------------------------------------------------------- wheel speed control (tune these on the floor)
// Each wheel follows a "ghost" position that moves at the commanded speed.
// duty = KS*sign(v) + KV*v           <- feedforward: the duty that should give speed v by itself
//      + KP*(ghost - wheel)          <- pulls the wheel back onto the ghost (fixes load, battery, friction)
//      + KD*(v - measured speed)     <- damping
#define CONTROL_HZ        100
#define MAX_WHEEL_SPEED   0.22f     // m/s. Full duty gave about 0.27 m/s in shapes (2600 counts/s)
#define KS                0.08f     // duty that just overcomes friction
#define KV                3.7f      // duty per m/s  (1 / 0.27)
#define KP                20.0f     // duty per metre behind the ghost (5 mm behind -> +0.10 duty)
#define KD                1.0f      // duty per m/s of speed error
#define MAX_LAG_M         0.02f     // the ghost never runs more than 2 cm ahead (stalled wheel -> no wind-up)
#define CMD_TIMEOUT_MS    500       // no /cmd_vel for this long -> stop (lost Wi-Fi, crashed laptop node, ...)

// ---------------------------------------------------------------- pen servo (MG90S, 50 Hz)
// Lever arm: the horn pushes the arm up from below; lower values lower the arm. Calibrated on the robot
// 2026-12-18 (SG90): up 1000, down 500. Never go much above 1000: the horn tips over the top and the arm falls.
// "up <us>" / "down <us>" on the USB console (idf.py monitor) override these and are saved in flash.
#define PEN_UP_US         1000
#define PEN_DOWN_US       500
#define PEN_MIN_US        500       // SG90/MG90S safe range
#define PEN_MAX_US        2500
// Flaky-servo workarounds (pen.c explains them). One pen change takes about
// RAMP + HOLD + RETRIES x (NUDGE + HOLD) = 200 + 120 + 2 x (60 + 120) = 680 ms:
// the robot server's pen_settle (0.8 s) must stay longer than that.
#define PEN_RAMP_MS       200       // time to sweep from one position to the other
#define PEN_HOLD_MS       120       // pause at the target after the ramp and after each nudge
#define PEN_NUDGE_US      60        // retry: nudge this far towards the other position (~5 deg) ...
#define PEN_NUDGE_MS      60        // ... for this long, then back
#define PEN_RETRIES       2         // nudges per pen change (0 = off)
#define PEN_REST_DOWN     1         // 1 = stop the pulses once down (servo limp, the band holds the pen)

// ---------------------------------------------------------------- ROS
#define ODOM_FRAME        "odom"
#define BASE_FRAME        "base_link"
#define IMU_FRAME         "imu_link"
#define IMU_PUBLISH_HZ    50
#define ODOM_PUBLISH_HZ   25
#define UROS_TASK_STACK   16000
#define UROS_TASK_PRIO    5
#define ROS_DOMAIN_ID     0         // must match ROS_DOMAIN_ID on the laptop (unset = 0)
