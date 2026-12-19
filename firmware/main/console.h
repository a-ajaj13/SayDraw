// console.h - commands typed in `idf.py monitor` (USB):
//   pen 1200   move the servo to 1200 us now (test only, not saved)
//   up 1200    use 1200 us for pen up from now on (saved)
//   down 900   use 900 us for pen down from now on (saved)
//   show       print the saved values
#pragma once

void console_start(void);
