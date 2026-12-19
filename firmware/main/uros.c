// uros.c - connects to the agent, creates the node, and reconnects when the agent or Wi-Fi drops.
//
//   WAITING:   ping the agent every 0.5 s (only once Wi-Fi is up)
//   CONNECTED: run the executor; ping every second; 3 failed pings -> destroy everything -> WAITING
//
// Timestamps: the clock is synced with the laptop (agent) after connecting and every 30 s,
// so the EKF gets real ROS times instead of "seconds since the ESP32 booted".
#include <math.h>
#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "sdkconfig.h"

#include <rcl/rcl.h>
#include <rclc/rclc.h>
#include <rclc/executor.h>
#include <rmw_microros/rmw_microros.h>
#include <rosidl_runtime_c/string_functions.h>
#include <geometry_msgs/msg/twist.h>
#include <std_msgs/msg/bool.h>
#include <nav_msgs/msg/odometry.h>
#include <sensor_msgs/msg/imu.h>

#include "config.h"
#include "control.h"
#include "pen.h"
#include "wifi.h"
#include "uros.h"

static const char *TAG = "uros";

#define IGNORE(fn) do { rcl_ret_t rc_ = (fn); (void)rc_; } while (0)   // result not needed

static rcl_allocator_t allocator;
static rcl_init_options_t init_options;
static rclc_support_t support;
static rcl_node_t node;
static rcl_subscription_t cmd_sub, pen_sub;
static rcl_publisher_t odom_pub, imu_pub;
static rcl_timer_t timer;
static rclc_executor_t executor;

static geometry_msgs__msg__Twist cmd_msg;
static std_msgs__msg__Bool pen_msg;
static nav_msgs__msg__Odometry odom_msg;
static sensor_msgs__msg__Imu imu_msg;

static volatile bool connected = false;
static unsigned tick = 0;

bool uros_connected(void) { return connected; }

// ---------------------------------------------------------------- callbacks
static void on_cmd(const void *msg)
{
    const geometry_msgs__msg__Twist *m = msg;
    control_set_cmd((float)m->linear.x, (float)m->angular.z);
}

static void on_pen(const void *msg)
{
    const std_msgs__msg__Bool *m = msg;
    pen_set(m->data);
    ESP_LOGI(TAG, "pen %s", m->data ? "down" : "up");
}

static void stamp(builtin_interfaces__msg__Time *t, int64_t sample_us)
{
    // ROS time of the sample = laptop-synced "now" minus how long ago the sample was taken
    int64_t ns = rmw_uros_epoch_nanos() - (esp_timer_get_time() - sample_us) * 1000LL;
    t->sec = (int32_t)(ns / 1000000000LL);
    t->nanosec = (uint32_t)(ns % 1000000000LL);
}

static void on_timer(rcl_timer_t *t, int64_t last_call_time)
{
    (void)last_call_time;
    if (t == NULL) return;
    robot_state_t s;
    control_get_state(&s);

    if (s.imu_ok) {
        stamp(&imu_msg.header.stamp, s.t_us);
        imu_msg.angular_velocity.x = s.gyro[0];
        imu_msg.angular_velocity.y = s.gyro[1];
        imu_msg.angular_velocity.z = s.gyro[2];
        imu_msg.linear_acceleration.x = s.accel[0];
        imu_msg.linear_acceleration.y = s.accel[1];
        imu_msg.linear_acceleration.z = s.accel[2];
        IGNORE(rcl_publish(&imu_pub, &imu_msg, NULL));    // best effort: a lost sample doesn't matter
    }

    if (tick++ % (IMU_PUBLISH_HZ / ODOM_PUBLISH_HZ) == 0) {
        stamp(&odom_msg.header.stamp, s.t_us);
        odom_msg.pose.pose.position.x = s.x;
        odom_msg.pose.pose.position.y = s.y;
        odom_msg.pose.pose.orientation.z = sinf(s.theta / 2.0f);
        odom_msg.pose.pose.orientation.w = cosf(s.theta / 2.0f);
        odom_msg.twist.twist.linear.x = s.v;
        odom_msg.twist.twist.angular.z = s.w;
        IGNORE(rcl_publish(&odom_pub, &odom_msg, NULL));  // a late ack returns an error, the reliable stream still resends it
    }
}

// ---------------------------------------------------------------- messages (once at boot)
static void init_messages(void)
{
    nav_msgs__msg__Odometry__init(&odom_msg);
    rosidl_runtime_c__String__assign(&odom_msg.header.frame_id, ODOM_FRAME);
    rosidl_runtime_c__String__assign(&odom_msg.child_frame_id, BASE_FRAME);
    // row-major 6x6 (x, y, z, roll, pitch, yaw). Huge = "not measured" (flat robot: z, roll, pitch).
    const double pose_cov[6] = { 1e-3, 1e-3, 1e6, 1e6, 1e6, 1e-2 };
    const double twist_cov[6] = { 1e-3, 1e-4, 1e6, 1e6, 1e6, 1e-2 };   // vy tiny: wheels can't slide sideways
    for (int i = 0; i < 6; i++) {
        odom_msg.pose.covariance[i * 7] = pose_cov[i];
        odom_msg.twist.covariance[i * 7] = twist_cov[i];
    }

    sensor_msgs__msg__Imu__init(&imu_msg);
    rosidl_runtime_c__String__assign(&imu_msg.header.frame_id, IMU_FRAME);
    imu_msg.orientation_covariance[0] = -1;          // REP-145: -1 = no orientation in this message
    for (int i = 0; i < 3; i++) {
        imu_msg.angular_velocity_covariance[i * 4] = 1e-4;
        imu_msg.linear_acceleration_covariance[i * 4] = 1e-2;
    }
}

// ---------------------------------------------------------------- entities (every (re)connect)
// Each flag says that piece was created, so a half-finished connect is cleaned up safely.
static bool have_support, have_node, have_cmd, have_pen, have_odom, have_imu, have_timer, have_exec;

#define CREATE(flag, fn) do { rcl_ret_t rc_ = (fn); if (rc_ != RCL_RET_OK) { \
    ESP_LOGE(TAG, "%s failed (%d)", #fn, (int)rc_); return false; } flag = true; } while (0)

static bool create_entities(void)
{
    CREATE(have_support, rclc_support_init_with_options(&support, 0, NULL, &init_options, &allocator));
    CREATE(have_node, rclc_node_init_default(&node, "saydraw_esp32", "", &support));

    CREATE(have_cmd, rclc_subscription_init_best_effort(&cmd_sub, &node,
           ROSIDL_GET_MSG_TYPE_SUPPORT(geometry_msgs, msg, Twist), "cmd_vel"));
    CREATE(have_pen, rclc_subscription_init_default(&pen_sub, &node,
           ROSIDL_GET_MSG_TYPE_SUPPORT(std_msgs, msg, Bool), "pen"));
    // Odometry is ~700 bytes, more than one UDP packet (512): only a reliable stream can split it.
    CREATE(have_odom, rclc_publisher_init_default(&odom_pub, &node,
           ROSIDL_GET_MSG_TYPE_SUPPORT(nav_msgs, msg, Odometry), "odom"));
    CREATE(have_imu, rclc_publisher_init_best_effort(&imu_pub, &node,
           ROSIDL_GET_MSG_TYPE_SUPPORT(sensor_msgs, msg, Imu), "imu/data"));
    // a reliable publish waits for the agent's ack; don't let a Wi-Fi hiccup block the node for 1 s
    rmw_uros_set_publisher_session_timeout(rcl_publisher_get_rmw_handle(&odom_pub), 50);

    CREATE(have_timer, rclc_timer_init_default2(&timer, &support, RCL_MS_TO_NS(1000 / IMU_PUBLISH_HZ), on_timer, true));

    executor = rclc_executor_get_zero_initialized_executor();
    CREATE(have_exec, rclc_executor_init(&executor, &support.context, 3, &allocator));
    CREATE(have_exec, rclc_executor_add_subscription(&executor, &cmd_sub, &cmd_msg, on_cmd, ON_NEW_DATA));
    CREATE(have_exec, rclc_executor_add_subscription(&executor, &pen_sub, &pen_msg, on_pen, ON_NEW_DATA));
    CREATE(have_exec, rclc_executor_add_timer(&executor, &timer));
    return true;
}

static void destroy_entities(void)
{
    if (have_support) {
        rmw_context_t *ctx = rcl_context_get_rmw_context(&support.context);
        if (ctx) rmw_uros_set_context_entity_destroy_session_timeout(ctx, 0);   // agent is gone: don't wait for it
    }
    if (have_exec)  IGNORE(rclc_executor_fini(&executor));
    if (have_timer) IGNORE(rcl_timer_fini(&timer));
    if (have_imu)   IGNORE(rcl_publisher_fini(&imu_pub, &node));
    if (have_odom)  IGNORE(rcl_publisher_fini(&odom_pub, &node));
    if (have_pen)   IGNORE(rcl_subscription_fini(&pen_sub, &node));
    if (have_cmd)   IGNORE(rcl_subscription_fini(&cmd_sub, &node));
    if (have_node)  IGNORE(rcl_node_fini(&node));
    if (have_support) IGNORE(rclc_support_fini(&support));
    have_support = have_node = have_cmd = have_pen = have_odom = have_imu = have_timer = have_exec = false;
}

// ---------------------------------------------------------------- task
static void uros_task(void *arg)
{
    allocator = rcl_get_default_allocator();
    init_options = rcl_get_zero_initialized_init_options();
    IGNORE(rcl_init_options_init(&init_options, allocator));
    IGNORE(rcl_init_options_set_domain_id(&init_options, ROS_DOMAIN_ID));
    rmw_init_options_t *rmw_options = rcl_init_options_get_rmw_init_options(&init_options);
    rmw_uros_options_set_udp_address(CONFIG_MICRO_ROS_AGENT_IP, CONFIG_MICRO_ROS_AGENT_PORT, rmw_options);
    init_messages();
    ESP_LOGI(TAG, "agent at %s:%s", CONFIG_MICRO_ROS_AGENT_IP, CONFIG_MICRO_ROS_AGENT_PORT);

    int64_t last_ping = 0, last_sync = 0;
    int failed_pings = 0;
    while (1) {
        int64_t now = esp_timer_get_time();

        if (!connected) {
            if (wifi_is_connected() && rmw_uros_ping_agent_options(200, 1, rmw_options) == RMW_RET_OK) {
                if (create_entities()) {
                    connected = true;
                    failed_pings = 0;
                    last_ping = now;
                    last_sync = 0;      // sync right away
                    ESP_LOGI(TAG, "connected to the agent");
                } else {
                    destroy_entities();
                }
            }
            if (!connected) vTaskDelay(pdMS_TO_TICKS(500));
            continue;
        }

        if (now - last_ping > 1000000) {
            last_ping = now;
            failed_pings = (rmw_uros_ping_agent(100, 1) == RMW_RET_OK) ? 0 : failed_pings + 1;
            if (failed_pings >= 3) {
                ESP_LOGW(TAG, "lost the agent, reconnecting");
                connected = false;
                destroy_entities();
                continue;
            }
        }
        // until the first sync works, retry every second; after that every 30 s
        int64_t sync_every = rmw_uros_epoch_synchronized() ? 30000000 : 1000000;
        if (last_sync == 0 || now - last_sync > sync_every) {
            last_sync = now;
            if (rmw_uros_sync_session(200) != RMW_RET_OK) ESP_LOGW(TAG, "time sync failed");
        }

        rclc_executor_spin_some(&executor, RCL_MS_TO_NS(10));
        vTaskDelay(1);                      // always let lower-priority tasks run
    }
}

void uros_start(void)
{
    xTaskCreatePinnedToCore(uros_task, "uros", UROS_TASK_STACK, NULL, UROS_TASK_PRIO, NULL, 1);
}
