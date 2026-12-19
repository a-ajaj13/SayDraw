// battery.h - 2S pack voltage (GPIO32) and the 5V rail from the buck (GPIO36), both through 100k/33k dividers
#pragma once

void battery_init(void);
float battery_volts(void);   // about 0 when the battery switch is off (USB only)
float rail5v_volts(void);    // the servo's supply; about 0 when the buck gives nothing
