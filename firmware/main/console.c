// console.c - line commands over the USB serial port (see console.h)
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/uart.h"
#include "config.h"
#include "pen.h"
#include "battery.h"
#include "console.h"

static void show(void)
{
    printf("pen: up %d us, down %d us, now %s | battery %.2f V | 5V rail (servo) %.2f V\n",
           pen_up_us(), pen_down_us(), pen_is_down() ? "down" : "up", battery_volts(), rail5v_volts());
}

static void run(char *line)
{
    char *cmd = strtok(line, " \t");
    char *arg = strtok(NULL, " \t");
    if (!cmd) return;
    int us = arg ? atoi(arg) : 0;
    bool ok_us = us >= PEN_MIN_US && us <= PEN_MAX_US;

    if (!strcmp(cmd, "show")) {
        show();
    } else if (ok_us && !strcmp(cmd, "pen")) {
        pen_pulse_us(us);
        printf("servo at %d us (test only)\n", us);
    } else if (ok_us && !strcmp(cmd, "up")) {
        pen_set_up_us(us);
        show();
    } else if (ok_us && !strcmp(cmd, "down")) {
        pen_set_down_us(us);
        show();
    } else {
        printf("commands: pen <us> | up <us> | down <us> | show   (us = %d..%d)\n", PEN_MIN_US, PEN_MAX_US);
    }
}

static void console_task(void *arg)
{
    char line[32];
    int n = 0;
    while (1) {
        uint8_t c;
        if (uart_read_bytes(UART_NUM_0, &c, 1, portMAX_DELAY) != 1) continue;
        if (c == '\r' || c == '\n') {
            if (n) { printf("\n"); line[n] = 0; run(line); n = 0; }
        } else if (c == 8 || c == 127) {                 // backspace
            if (n) { n--; printf("\b \b"); fflush(stdout); }
        } else if (n < (int)sizeof line - 1) {
            line[n++] = (char)c;
            putchar(c);                                  // echo, the monitor doesn't show what you type
            fflush(stdout);
        }
    }
}

void console_start(void)
{
    ESP_ERROR_CHECK(uart_driver_install(UART_NUM_0, 256, 0, 0, NULL, 0));
    xTaskCreatePinnedToCore(console_task, "console", 3072, NULL, 2, NULL, 0);
}
