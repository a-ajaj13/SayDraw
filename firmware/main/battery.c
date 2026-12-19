// battery.c - same ADC setup and dividers as shapes.c: battery on GPIO32, 5V rail on GPIO36 (SVP)
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_err.h"
#include "battery.h"

#define BATT_CHANNEL  ADC_CHANNEL_4             // GPIO32
#define RAIL_CHANNEL  ADC_CHANNEL_0             // GPIO36 / SVP
#define DIVIDER       (133.0f / 33.0f)          // 100k + 33k, both meters

static adc_oneshot_unit_handle_t adc;
static adc_cali_handle_t cali;
static SemaphoreHandle_t lock;                  // read from the main loop and from the console

void battery_init(void)
{
    lock = xSemaphoreCreateMutex();
    adc_oneshot_unit_init_cfg_t u = { .unit_id = ADC_UNIT_1 };
    ESP_ERROR_CHECK(adc_oneshot_new_unit(&u, &adc));
    adc_oneshot_chan_cfg_t c = { .atten = ADC_ATTEN_DB_12, .bitwidth = ADC_BITWIDTH_DEFAULT };
    ESP_ERROR_CHECK(adc_oneshot_config_channel(adc, BATT_CHANNEL, &c));
    ESP_ERROR_CHECK(adc_oneshot_config_channel(adc, RAIL_CHANNEL, &c));
    adc_cali_line_fitting_config_t cc = { .unit_id = ADC_UNIT_1, .atten = ADC_ATTEN_DB_12,
                                          .bitwidth = ADC_BITWIDTH_DEFAULT, .default_vref = 1100 };
    ESP_ERROR_CHECK(adc_cali_create_scheme_line_fitting(&cc, &cali));
}

static float read_volts(adc_channel_t ch)
{
    int sum = 0;
    xSemaphoreTake(lock, portMAX_DELAY);
    for (int i = 0; i < 16; i++) {
        int raw = 0, mv = 0;
        adc_oneshot_read(adc, ch, &raw);
        adc_cali_raw_to_voltage(cali, raw, &mv);
        sum += mv;
    }
    xSemaphoreGive(lock);
    return sum / 16.0f / 1000.0f * DIVIDER;
}

float battery_volts(void) { return read_volts(BATT_CHANNEL); }
float rail5v_volts(void) { return read_volts(RAIL_CHANNEL); }
