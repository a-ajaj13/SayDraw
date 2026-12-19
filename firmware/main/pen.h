// pen.h - pen servo
#pragma once
#include <stdbool.h>

void pen_init(void);         // loads the saved up/down values, starts with the pen up
void pen_set(bool down);
bool pen_is_down(void);

void pen_pulse_us(int us);   // move the servo to any pulse width now (calibration only)
void pen_set_up_us(int us);  // change and save the "up" pulse width
void pen_set_down_us(int us);
int pen_up_us(void);
int pen_down_us(void);
