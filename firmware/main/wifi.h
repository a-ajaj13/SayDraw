// wifi.h - station mode, reconnects forever (the component's own Wi-Fi code gives up after 5 tries)
#pragma once
#include <stdbool.h>

void wifi_start(void);        // SSID/password from menuconfig -> micro-ROS Settings -> WiFi Configuration
bool wifi_is_connected(void);
