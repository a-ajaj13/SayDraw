idf_component_register(
    SRCS "main.c" "motors.c" "encoders.c" "imu.c" "pen.c" "battery.c" "control.c" "wifi.c" "uros.c" "console.c"
    INCLUDE_DIRS "."
    REQUIRES micro_ros_espidf_component esp_driver_ledc esp_driver_pcnt esp_driver_i2c esp_driver_gpio esp_driver_uart
             esp_adc esp_wifi esp_netif esp_event nvs_flash esp_timer
)
