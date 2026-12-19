// pen.c - pen servo on a 50 Hz LEDC channel
//
// How the servo works: the pulse width IS the angle (absolute, "go to X", never "move by X").
// The ESP32 repeats the pulse 50 times a second without stopping. Inside the servo a potentiometer
// measures the horn, and the servo's own chip drives the motor until the two match. No wire comes back,
// so neither the ESP32 nor ROS can know whether the horn really moved.
//
// Workarounds for a weak or flaky servo. Every pen change runs this sequence in the pen task:
//   ramp   move in small steps over PEN_RAMP_MS instead of one jump: smaller current spike, less sag
//   retry  then nudge PEN_NUDGE_US towards the other position and back, PEN_RETRIES times: a servo that
//          missed the move gets fresh changes to react to; one that made it only twitches a few degrees
//   rest   once DOWN, stop the pulses: the servo goes limp, so it stops pushing on its end stop and
//          fighting the rubber band, and the band alone presses the pen. UP keeps holding the arm.
// Repeats of the same state (the robot server sends each pen command several times) are ignored,
// so they don't restart a sequence that is already running.
//
// The up/down pulse widths start from config.h; "up <us>" / "down <us>" on the USB console
// change them and save them in flash (NVS), so they survive reboots and reflashing.
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/ledc.h"
#include "esp_err.h"
#include "esp_log.h"
#include "nvs.h"
#include "config.h"
#include "pen.h"

#define FRAME_MS 20                          // one servo pulse period

static const char *TAG = "pen";
static TaskHandle_t task;
static volatile bool down_now = false;       // the state last asked for
static volatile bool forced = false;         // the console moved the servo: redo the next pen_set even if same state
static volatile uint32_t gen = 0;            // +1 on every request: a running sequence sees it and stops
static volatile int up_us = PEN_UP_US, down_us = PEN_DOWN_US;
static volatile int cur_us = PEN_UP_US;      // pulse being sent (or the last one sent, while resting)

static int clamp_us(int us) { return us < PEN_MIN_US ? PEN_MIN_US : us > PEN_MAX_US ? PEN_MAX_US : us; }

static void output(int us)                   // 0 = no pulses: the servo goes limp
{
    ledc_set_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_5, us ? (uint32_t)clamp_us(us) * 16384 / 20000 : 0);   // 14-bit, 20 ms
    ledc_update_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_5);
}

void pen_pulse_us(int us)                    // console: jump straight there, cancel any running sequence
{
    gen++;
    forced = true;
    cur_us = clamp_us(us);
    output(cur_us);
}

// Wait n servo frames. false = a newer request came in: stop this sequence.
static bool wait_frames(uint32_t g, int n)
{
    for (int i = 0; i < n; i++) {
        vTaskDelay(pdMS_TO_TICKS(FRAME_MS));
        if (gen != g) return false;
    }
    return true;
}

static void run_sequence(uint32_t g, bool down)
{
    const int target = down ? down_us : up_us;
    const int other = down ? up_us : down_us;
    const int from = cur_us;
    const int steps = PEN_RAMP_MS / FRAME_MS > 0 ? PEN_RAMP_MS / FRAME_MS : 1;
    ESP_LOGI(TAG, "%s: %d -> %d us", down ? "down" : "up", from, target);

    for (int i = 1; i <= steps; i++) {                       // ramp
        cur_us = from + (target - from) * i / steps;
        output(cur_us);
        if (!wait_frames(g, 1)) return;
    }
    if (!wait_frames(g, PEN_HOLD_MS / FRAME_MS)) return;

    const int nudge = other > target ? PEN_NUDGE_US : -PEN_NUDGE_US;
    for (int i = 0; i < PEN_RETRIES; i++) {                  // retry
        output(target + nudge);
        if (!wait_frames(g, PEN_NUDGE_MS / FRAME_MS)) return;
        output(target);
        if (!wait_frames(g, PEN_HOLD_MS / FRAME_MS)) return;
    }

    if (down && PEN_REST_DOWN) {                             // rest
        output(0);
        ESP_LOGI(TAG, "down: resting (no pulses)");
    }
}

static void pen_task(void *arg)
{
    for (;;) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        uint32_t g = gen;
        run_sequence(g, down_now);
    }
}

static void load(void)
{
    nvs_handle_t h;
    if (nvs_open("pen", NVS_READONLY, &h) != ESP_OK) return;     // nothing saved yet: keep config.h values
    int32_t v;
    if (nvs_get_i32(h, "up", &v) == ESP_OK) up_us = clamp_us(v);
    if (nvs_get_i32(h, "down", &v) == ESP_OK) down_us = clamp_us(v);
    nvs_close(h);
}

static void save(const char *key, int us)
{
    nvs_handle_t h;
    if (nvs_open("pen", NVS_READWRITE, &h) != ESP_OK) return;
    nvs_set_i32(h, key, us);
    nvs_commit(h);
    nvs_close(h);
}

void pen_init(void)
{
    ledc_timer_config_t t = { .speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = LEDC_TIMER_14_BIT,
                              .timer_num = LEDC_TIMER_2, .freq_hz = 50, .clk_cfg = LEDC_AUTO_CLK };
    ESP_ERROR_CHECK(ledc_timer_config(&t));
    ledc_channel_config_t c = { .gpio_num = PIN_SERVO, .speed_mode = LEDC_LOW_SPEED_MODE, .channel = LEDC_CHANNEL_5,
                                .timer_sel = LEDC_TIMER_2, .duty = 0, .hpoint = 0 };
    ESP_ERROR_CHECK(ledc_channel_config(&c));
    load();
    ESP_LOGI(TAG, "up %d us, down %d us", up_us, down_us);
    cur_us = up_us;                          // start with the pen up, straight away
    output(cur_us);
    xTaskCreatePinnedToCore(pen_task, "pen", 3072, NULL, 3, &task, 0);
}

void pen_set(bool down)
{
    if (down == down_now && !forced) return;  // same state again: its sequence already ran / is running
    forced = false;
    down_now = down;
    gen++;
    xTaskNotifyGive(task);
}

bool pen_is_down(void) { return down_now; }

void pen_set_up_us(int us)
{
    up_us = clamp_us(us);
    save("up", up_us);
    if (!down_now) pen_pulse_us(up_us);
}

void pen_set_down_us(int us)
{
    down_us = clamp_us(us);
    save("down", down_us);
    if (down_now) pen_pulse_us(down_us);
}

int pen_up_us(void) { return up_us; }
int pen_down_us(void) { return down_us; }
