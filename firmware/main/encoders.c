// encoders.c - same PCNT setup as shapes.c (tested on this robot)
// The hardware counter only goes to +-30000; accum_count + watch points at the limits
// make the driver keep the overflows, so the count never wraps.
#include "driver/gpio.h"
#include "driver/pulse_cnt.h"
#include "esp_log.h"
#include "config.h"
#include "encoders.h"

static pcnt_unit_handle_t enc_l, enc_r;

static pcnt_unit_handle_t enc_new(int a, int b)
{
    pcnt_unit_handle_t u;
    pcnt_unit_config_t uc = { .low_limit = -30000, .high_limit = 30000, .flags.accum_count = true };
    ESP_ERROR_CHECK(pcnt_new_unit(&uc, &u));
    pcnt_glitch_filter_config_t gf = { .max_glitch_ns = 10000 };   // motor PWM spikes are shorter than this
    ESP_ERROR_CHECK(pcnt_unit_set_glitch_filter(u, &gf));
    pcnt_chan_config_t ca = { .edge_gpio_num = a, .level_gpio_num = b };
    pcnt_chan_config_t cb = { .edge_gpio_num = b, .level_gpio_num = a };
    pcnt_channel_handle_t cha, chb;
    esp_log_level_set("gpio", ESP_LOG_NONE);
    ESP_ERROR_CHECK(pcnt_new_channel(u, &ca, &cha));
    ESP_ERROR_CHECK(pcnt_new_channel(u, &cb, &chb));
    esp_log_level_set("gpio", ESP_LOG_INFO);
    ESP_ERROR_CHECK(pcnt_channel_set_edge_action(cha, PCNT_CHANNEL_EDGE_ACTION_DECREASE, PCNT_CHANNEL_EDGE_ACTION_INCREASE));
    ESP_ERROR_CHECK(pcnt_channel_set_level_action(cha, PCNT_CHANNEL_LEVEL_ACTION_KEEP, PCNT_CHANNEL_LEVEL_ACTION_INVERSE));
    ESP_ERROR_CHECK(pcnt_channel_set_edge_action(chb, PCNT_CHANNEL_EDGE_ACTION_INCREASE, PCNT_CHANNEL_EDGE_ACTION_DECREASE));
    ESP_ERROR_CHECK(pcnt_channel_set_level_action(chb, PCNT_CHANNEL_LEVEL_ACTION_KEEP, PCNT_CHANNEL_LEVEL_ACTION_INVERSE));
    ESP_ERROR_CHECK(pcnt_unit_add_watch_point(u, 30000));
    ESP_ERROR_CHECK(pcnt_unit_add_watch_point(u, -30000));
    ESP_ERROR_CHECK(pcnt_unit_enable(u));
    ESP_ERROR_CHECK(pcnt_unit_clear_count(u));
    ESP_ERROR_CHECK(pcnt_unit_start(u));
    return u;
}

void encoders_init(void)
{
    gpio_config_t r = { .pin_bit_mask = (1ULL << PIN_ENC_RA) | (1ULL << PIN_ENC_RB), .mode = GPIO_MODE_INPUT,
                        .pull_up_en = GPIO_PULLUP_ENABLE, .pull_down_en = GPIO_PULLDOWN_DISABLE, .intr_type = GPIO_INTR_DISABLE };
    gpio_config_t l = { .pin_bit_mask = (1ULL << PIN_ENC_LA) | (1ULL << PIN_ENC_LB), .mode = GPIO_MODE_INPUT,
                        .pull_up_en = GPIO_PULLUP_DISABLE, .pull_down_en = GPIO_PULLDOWN_DISABLE, .intr_type = GPIO_INTR_DISABLE };
    ESP_ERROR_CHECK(gpio_config(&r));
    ESP_ERROR_CHECK(gpio_config(&l));
    enc_l = enc_new(PIN_ENC_LA, PIN_ENC_LB);
    enc_r = enc_new(PIN_ENC_RA, PIN_ENC_RB);
    gpio_pullup_en(PIN_ENC_RA);   // pcnt_new_channel resets the pins, so turn the pull-ups back on
    gpio_pullup_en(PIN_ENC_RB);
}

void encoders_read(int32_t *left, int32_t *right)
{
    int l = 0, r = 0;
    pcnt_unit_get_count(enc_l, &l);
    pcnt_unit_get_count(enc_r, &r);
    *left = ENC_L_SIGN * l;
    *right = ENC_R_SIGN * r;
}
