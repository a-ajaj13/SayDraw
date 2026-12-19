// motors.c - same drive scheme as shapes.c (tested on this robot)
//
// TA6586: IN1=H IN2=L forward, IN1=L IN2=H reverse, both H = brake.
// "Slow decay" PWM: one input stays high, the other is high for the OFF part of each period,
// so the motor brakes between pushes instead of freewheeling. Speed then follows duty almost linearly.
#include <math.h>
#include "driver/ledc.h"
#include "esp_err.h"
#include "config.h"
#include "motors.h"

#define PWM_HZ   1000
#define PWM_BITS LEDC_TIMER_10_BIT
#define PWM_MAX  (1 << 10)

static const int pins[4] = { PIN_L_IN1, PIN_L_IN2, PIN_R_IN1, PIN_R_IN2 };

static void pwm(int i, uint32_t duty)
{
    ledc_set_duty(LEDC_LOW_SPEED_MODE, (ledc_channel_t)(LEDC_CHANNEL_1 + i), duty);
    ledc_update_duty(LEDC_LOW_SPEED_MODE, (ledc_channel_t)(LEDC_CHANNEL_1 + i));
}

void motors_init(void)
{
    ledc_timer_config_t t = { .speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = PWM_BITS,
                              .timer_num = LEDC_TIMER_1, .freq_hz = PWM_HZ, .clk_cfg = LEDC_AUTO_CLK };
    ESP_ERROR_CHECK(ledc_timer_config(&t));
    for (int i = 0; i < 4; i++) {
        ledc_channel_config_t c = { .gpio_num = pins[i], .speed_mode = LEDC_LOW_SPEED_MODE,
                                    .channel = (ledc_channel_t)(LEDC_CHANNEL_1 + i), .timer_sel = LEDC_TIMER_1,
                                    .duty = 0, .hpoint = 0 };
        ESP_ERROR_CHECK(ledc_channel_config(&c));
    }
}

static void motor(int side, float u)       // side 0 = left, 1 = right
{
    if (u > 1) u = 1;
    if (u < -1) u = -1;
    uint32_t off = (uint32_t)((1.0f - fabsf(u)) * PWM_MAX);
    if (u >= 0) { pwm(side * 2, PWM_MAX); pwm(side * 2 + 1, off); }
    else        { pwm(side * 2, off);     pwm(side * 2 + 1, PWM_MAX); }
}

void motors_set(float left, float right) { motor(0, left); motor(1, right); }
void motors_brake(void) { for (int i = 0; i < 4; i++) pwm(i, PWM_MAX); }
void motors_coast(void) { for (int i = 0; i < 4; i++) pwm(i, 0); }
