// main.c - SayDraw robot firmware (ESP-IDF + micro-ROS over Wi-Fi)
//
// The laptop drives it with /cmd_vel and /pen, and gets /odom and /imu/data back (see uros.h).
// Boot: keep the robot still for 2 s while the gyro zeroes.
// Status LED: on during boot (~3 s), then slow blink = no Wi-Fi, fast blink = Wi-Fi but no agent,
// on = connected to ROS, and OFF while the ESP32 has the pen down (shows it got /pen).
// Flicker that keeps restarting = the board is resetting (weak power).
#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "esp_system.h"
#include "nvs_flash.h"
#include "config.h"
#include "console.h"
#include "motors.h"
#include "encoders.h"
#include "imu.h"
#include "pen.h"
#include "battery.h"
#include "control.h"
#include "wifi.h"
#include "uros.h"

static const char *TAG = "saydraw";

void app_main(void)
{
    if (PIN_STATUS_LED >= 0) {              // LED on from the first instant: solid during boot
        gpio_reset_pin(PIN_STATUS_LED);
        gpio_set_direction(PIN_STATUS_LED, GPIO_MODE_OUTPUT);
        gpio_set_level(PIN_STATUS_LED, 1);
    }
    ESP_LOGI(TAG, "reset reason %d (1 power-on, 3 software, 4 panic, 9 brownout)", (int)esp_reset_reason());
    esp_err_t r = nvs_flash_init();          // flash storage: the saved pen values live here
    if (r == ESP_ERR_NVS_NO_FREE_PAGES || r == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        r = nvs_flash_init();
    }
    ESP_ERROR_CHECK(r);
    motors_init();
    motors_coast();
    pen_init();
    console_start();
    encoders_init();
    battery_init();
    bool imu = imu_init();
    ESP_LOGI(TAG, "SayDraw firmware. Battery %.2f V. IMU %s", battery_volts(), imu ? "found" : "NOT FOUND");
    ESP_LOGI(TAG, "keep the robot still: zeroing the gyro");
    control_start(imu);
    wifi_start();
    uros_start();

    int n = 0;
    while (1) {
        vTaskDelay(pdMS_TO_TICKS(100));
        n++;
        if (PIN_STATUS_LED >= 0) {
            int on = uros_connected() ? !pen_is_down() : wifi_is_connected() ? (n % 2) : (n / 5) % 2;
            gpio_set_level(PIN_STATUS_LED, on);
        }
        if (n % 50 == 0) {                  // every 5 s
            robot_state_t s;
            control_get_state(&s);
            ESP_LOGI(TAG, "battery %.2f V | 5V rail %.2f V | wifi %s | agent %s | odom x %.3f y %.3f th %.1f deg",
                     battery_volts(), rail5v_volts(), wifi_is_connected() ? "up" : "DOWN", uros_connected() ? "connected" : "waiting",
                     s.x, s.y, s.theta * 57.2958f);
        }
    }
}
