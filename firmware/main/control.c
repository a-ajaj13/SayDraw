// control.c - the 100 Hz loop (core 1, high priority, never touches the network)
//
// Each tick:
//   1. read the encoders -> wheel speeds -> odometry (x, y, theta)
//   2. /cmd_vel (v, w) -> target speed of each wheel -> duty (see the formula in config.h)
//   3. read the IMU, remove the gyro bias (re-learned whenever the robot stands still)
//   4. store a snapshot that the micro-ROS task publishes
// No fresh /cmd_vel for CMD_TIMEOUT_MS -> brake. That is the safety net for lost Wi-Fi.
#include <math.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "config.h"
#include "motors.h"
#include "encoders.h"
#include "imu.h"
#include "control.h"

static const char *TAG = "control";

static portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
static float cmd_v = 0, cmd_w = 0;
static int64_t cmd_t_us = -1;               // -1 = never received
static robot_state_t state;
static bool have_imu;
static float gyro_bias[3];

void control_set_cmd(float v, float w)
{
    taskENTER_CRITICAL(&lock);
    cmd_v = v; cmd_w = w; cmd_t_us = esp_timer_get_time();
    taskEXIT_CRITICAL(&lock);
}

void control_get_state(robot_state_t *out)
{
    taskENTER_CRITICAL(&lock);
    *out = state;
    taskEXIT_CRITICAL(&lock);
}

static float clampf(float x, float lo, float hi) { return x < lo ? lo : x > hi ? hi : x; }

static float feedforward(float v)
{
    if (v == 0) return 0;
    return (v > 0 ? KS : -KS) + KV * v;
}

static void zero_gyro(void)                 // average the gyro while the robot stands still
{
    float g[3], a[3], sum[3] = { 0 }, lo = 1e9, hi = -1e9;
    int n = 0;
    for (int i = 0; i < 200; i++) {
        if (imu_read(g, a)) {
            for (int k = 0; k < 3; k++) sum[k] += g[k];
            if (g[2] < lo) lo = g[2];
            if (g[2] > hi) hi = g[2];
            n++;
        }
        vTaskDelay(pdMS_TO_TICKS(10));
    }
    if (!n) { ESP_LOGW(TAG, "gyro: no readings"); return; }
    for (int k = 0; k < 3; k++) gyro_bias[k] = sum[k] / n;
    if (hi - lo > 0.07f)                    // about 4 deg/s
        ESP_LOGW(TAG, "gyro: the robot moved while zeroing (spread %.1f deg/s). It re-learns when it stands still.",
                 (hi - lo) * 57.3f);
    else
        ESP_LOGI(TAG, "gyro zeroed, z offset %.2f deg/s", gyro_bias[2] * 57.3f);
}

static void control_task(void *arg)
{
    const float half_track = TRACK_WIDTH_M / 2.0f;
    const float alpha = 0.2f;               // speed filter (100 Hz -> about 50 ms smoothing)
    const float bias_alpha = 0.002f;        // gyro bias follows over about 5 s while standing still

    int32_t prev_l, prev_r;
    encoders_read(&prev_l, &prev_r);
    float ghost_l = prev_l * M_PER_COUNT, ghost_r = prev_r * M_PER_COUNT;
    float vl = 0, vr = 0, x = 0, y = 0, theta = 0;
    int still_ticks = 0;
    bool braked = true;
    int64_t t_prev = esp_timer_get_time();
    TickType_t wake = xTaskGetTickCount();

    while (1) {
        vTaskDelayUntil(&wake, pdMS_TO_TICKS(1000 / CONTROL_HZ));
        int64_t now = esp_timer_get_time();
        float dt = (now - t_prev) / 1e6f;
        t_prev = now;
        if (dt <= 0) continue;

        // 1. encoders -> speeds -> odometry
        int32_t pl, pr;
        encoders_read(&pl, &pr);
        float dl = (pl - prev_l) * M_PER_COUNT, dr = (pr - prev_r) * M_PER_COUNT;
        bool wheels_still = (pl == prev_l && pr == prev_r);
        prev_l = pl; prev_r = pr;
        vl += alpha * (dl / dt - vl);
        vr += alpha * (dr / dt - vr);
        float ds = (dl + dr) / 2.0f, dth = (dr - dl) / TRACK_WIDTH_M;
        x += ds * cosf(theta + dth / 2.0f);
        y += ds * sinf(theta + dth / 2.0f);
        theta += dth;
        if (theta > (float)M_PI) theta -= 2.0f * (float)M_PI;
        if (theta < -(float)M_PI) theta += 2.0f * (float)M_PI;

        // 2. command -> wheel targets -> duty
        float v, w; int64_t t_cmd;
        taskENTER_CRITICAL(&lock);
        v = cmd_v; w = cmd_w; t_cmd = cmd_t_us;
        taskEXIT_CRITICAL(&lock);
        bool fresh = t_cmd >= 0 && (now - t_cmd) < CMD_TIMEOUT_MS * 1000LL;
        float tl = 0, tr = 0;
        if (fresh) {
            tl = v - w * half_track;
            tr = v + w * half_track;
            float m = fmaxf(fabsf(tl), fabsf(tr));
            if (m > MAX_WHEEL_SPEED) { tl *= MAX_WHEEL_SPEED / m; tr *= MAX_WHEEL_SPEED / m; }  // keeps the curve
        }
        float pos_l = pl * M_PER_COUNT, pos_r = pr * M_PER_COUNT;
        if (tl == 0 && tr == 0) {
            if (!braked) motors_brake();
            braked = true;
            ghost_l = pos_l; ghost_r = pos_r;  // restart the ghosts from here next time
        } else {
            braked = false;
            ghost_l = clampf(ghost_l + tl * dt, pos_l - MAX_LAG_M, pos_l + MAX_LAG_M);
            ghost_r = clampf(ghost_r + tr * dt, pos_r - MAX_LAG_M, pos_r + MAX_LAG_M);
            float ul = feedforward(tl) + KP * (ghost_l - pos_l) + KD * (tl - vl);
            float ur = feedforward(tr) + KP * (ghost_r - pos_r) + KD * (tr - vr);
            motors_set(ul, ur);
        }

        // 3. IMU
        float g[3] = { 0 }, a[3] = { 0 };
        bool imu_ok = have_imu && imu_read(g, a);
        if (imu_ok) {
            still_ticks = (wheels_still && braked) ? still_ticks + 1 : 0;
            if (still_ticks > CONTROL_HZ / 2)
                for (int k = 0; k < 3; k++) gyro_bias[k] += bias_alpha * (g[k] - gyro_bias[k]);
            for (int k = 0; k < 3; k++) g[k] -= gyro_bias[k];
        }

        // 4. snapshot for the micro-ROS task
        taskENTER_CRITICAL(&lock);
        state.t_us = now;
        state.x = x; state.y = y; state.theta = theta;
        state.v = (vl + vr) / 2.0f;
        state.w = (vr - vl) / TRACK_WIDTH_M;
        state.imu_ok = imu_ok;
        memcpy(state.gyro, g, sizeof g);
        memcpy(state.accel, a, sizeof a);
        taskEXIT_CRITICAL(&lock);
    }
}

void control_start(bool imu_present)
{
    have_imu = imu_present;
    if (have_imu) zero_gyro();
    xTaskCreatePinnedToCore(control_task, "control", 4096, NULL, 10, NULL, 1);
}
