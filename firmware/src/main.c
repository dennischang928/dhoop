/*
 * GY-521 IMU + GY-MAX30102 reader for Seeed XIAO ESP32S3.
 *
 *   IMU (MPU6050 / MPU6500)  @ 0x68  -> yaw, pitch, roll (complementary filter)
 *   MAX30102                 @ 0x57  -> heart rate from the IR channel
 *
 * Output over USB serial (115200) and BLE (Nordic UART Service, device
 * "Dhoop"), one line every 40 ms, in the "name:value,name:value"
 * format that serial plotters understand. BPM is also sent on the
 * standard BLE Heart Rate Service. See ble.c.
 *
 *   yaw:12.3,pitch:-4.5,roll:1.2,bpm:72,pulse:31.4,ir_k:118.2,q:64,mot:0,steps:1234,act:2,spm:108
 *
 *   yaw/pitch/roll  degrees (yaw is gyro-only and drifts slowly)
 *   bpm             heart rate, 0 until a reading is locked
 *   pulse           IR pulse waveform, scaled to about +/-50
 *   ir_k            raw IR reading / 1000 (touching skin when > 20)
 *   q               heart-signal quality 0-100 (see heart.c)
 *   mot             1 while the IMU sees movement (heart rate paused)
 *   steps           steps since power-on (see activity.c)
 *   act             0 still, 1 moving, 2 walking, 3 running
 *   spm             cadence, steps per minute (0 when not stepping)
 *
 * Build env "raw" (pio run -e raw) instead prints every 100 Hz IR sample
 * for offline analysis with tools/hr_replay.c.
 *
 * Uses the new ESP-IDF I2C master driver (driver/i2c_master.h).
 */
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"

#include "activity.h"
#include "ble.h"
#include "heart.h"

static const char *TAG = "sensors";

#define BLE_NAME          "Dhoop"

/* ---------- Pins and bus ---------- */
#define I2C_SDA_GPIO      GPIO_NUM_5   /* D4 */
#define I2C_SCL_GPIO      GPIO_NUM_6   /* D5 */
#define I2C_FREQ_HZ       100000
#define I2C_TIMEOUT_MS    50
#define LED_GPIO          GPIO_NUM_21  /* active LOW */

/* ---------- Sensor addresses (confirmed by bus scan) ---------- */
#define IMU_ADDR          0x68         /* GY-521, AD0 low; chip is an MPU6500 (WHO_AM_I 0x70) */
#define MAX30102_ADDR     0x57         /* GY-MAX30102, PART_ID 0x15 */

/* ---------- IMU registers ---------- */
#define IMU_SMPLRT_DIV    0x19
#define IMU_CONFIG        0x1A
#define IMU_GYRO_CONFIG   0x1B
#define IMU_ACCEL_CONFIG  0x1C
#define IMU_ACCEL_XOUT_H  0x3B
#define IMU_PWR_MGMT_1    0x6B
#define IMU_WHO_AM_I      0x75
#define ACCEL_LSB_PER_G   16384.0f     /* +/-2 g */
#define GYRO_LSB_PER_DPS  131.0f       /* +/-250 dps */

/* ---------- MAX30102 registers ---------- */
#define MAX_FIFO_WR_PTR   0x04
#define MAX_OVF_COUNTER   0x05
#define MAX_FIFO_RD_PTR   0x06
#define MAX_FIFO_DATA     0x07
#define MAX_FIFO_CONFIG   0x08
#define MAX_MODE_CONFIG   0x09
#define MAX_SPO2_CONFIG   0x0A
#define MAX_LED1_PA       0x0C         /* red */
#define MAX_LED2_PA       0x0D         /* IR */
#define MAX_PART_ID       0xFF
#define MAX_SAMPLE_HZ     100          /* 400 sps / 4-sample average */

/* ---------- Loop timing ---------- */
#define LOOP_PERIOD_MS    10           /* 100 Hz sensor loop */
#define PRINT_EVERY       4            /* print at 25 Hz */
#define COMP_ALPHA        0.98f        /* complementary filter gyro weight */
#define RAD2DEG           57.29578f

/* ---------- IR LED auto-gain ---------- */
/* Keep the IR reading near half of the 18-bit full scale: weak wrist
 * signals get more LED current, a fingertip gets less (no saturation). */
#define AGC_TARGET        130000
#define AGC_LOW           60000
#define AGC_HIGH          220000
#define AGC_LED_MIN       0x04         /* 0.2 mA per step */
#define AGC_LED_MAX       0xFF         /* ~51 mA */
#define AGC_LED_START     0x24         /* ~7 mA */
#define AGC_EVERY         50           /* samples between adjustments (0.5 s) */

/* ---------- Gyro drift control ---------- */
#define CAL_MAX_STD_DPS   0.3f         /* boot calibration rejected if noisier (board moved) */
#define STILL_GYRO_DPS    2.0f         /* "still" = every axis below this ... */
#define STILL_ACCEL_G     0.03f        /* ... and |accel| within this of 1 g ... */
#define STILL_SAMPLES     100          /* ... for 1 s */
#define BIAS_LEARN_RATE   0.002f       /* per sample while still (~5 s time constant) */
#define BIAS_SAVE_MS      (5 * 60 * 1000)  /* save learned bias to flash at most every 5 min */
#define BIAS_SAVE_DELTA   0.1f         /* ... and only if it moved this much (dps) */

/* ---------- Motion gate (IMU) ---------- */
/* Heart-rate windows with movement above these are discarded. */
#define MOTION_GYRO_DPS   25.0f
#define MOTION_ACCEL_G    0.06f

static i2c_master_bus_handle_t s_bus;
static i2c_master_dev_handle_t s_imu;
static i2c_master_dev_handle_t s_max;

/* ================= I2C helpers ================= */

static esp_err_t add_dev(uint8_t addr, i2c_master_dev_handle_t *out)
{
    i2c_device_config_t cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = addr,
        .scl_speed_hz = I2C_FREQ_HZ,
    };
    return i2c_master_bus_add_device(s_bus, &cfg, out);
}

static esp_err_t wr(i2c_master_dev_handle_t d, uint8_t reg, uint8_t val)
{
    uint8_t buf[2] = { reg, val };
    return i2c_master_transmit(d, buf, 2, I2C_TIMEOUT_MS);
}

static esp_err_t rd(i2c_master_dev_handle_t d, uint8_t reg, uint8_t *out, size_t n)
{
    return i2c_master_transmit_receive(d, &reg, 1, out, n, I2C_TIMEOUT_MS);
}

/* Read an ID register, retrying for up to ~1 s: sensors can be slow to answer
 * right after power-up, and one failed read must not disable them for good. */
static bool probe_id(i2c_master_dev_handle_t d, uint8_t reg, uint8_t *id)
{
    for (int attempt = 0; attempt < 10; attempt++) {
        if (rd(d, reg, id, 1) == ESP_OK) {
            return true;
        }
        vTaskDelay(pdMS_TO_TICKS(100));
    }
    return false;
}

/* ================= IMU ================= */

typedef struct {
    float ax, ay, az;  /* g */
    float gx, gy, gz;  /* dps */
} imu_sample_t;

static float s_gbias[3];

/* Gyro bias persists in NVS so a boot while the board is moving (e.g. worn
 * on the wrist) can reuse the last good calibration. */
static bool bias_load(float b[3])
{
    nvs_handle_t h;
    if (nvs_open("imu", NVS_READONLY, &h) != ESP_OK) {
        return false;
    }
    size_t len = 3 * sizeof(float);
    esp_err_t err = nvs_get_blob(h, "gbias", b, &len);
    nvs_close(h);
    return err == ESP_OK && len == 3 * sizeof(float);
}

static void bias_save(const float b[3])
{
    nvs_handle_t h;
    if (nvs_open("imu", NVS_READWRITE, &h) == ESP_OK) {
        nvs_set_blob(h, "gbias", b, 3 * sizeof(float));
        nvs_commit(h);
        nvs_close(h);
    }
}

static esp_err_t imu_read(imu_sample_t *s)
{
    uint8_t b[14];
    esp_err_t err = rd(s_imu, IMU_ACCEL_XOUT_H, b, sizeof(b));
    if (err != ESP_OK) {
        return err;
    }
    int16_t v[7];
    for (int i = 0; i < 7; i++) {
        v[i] = (int16_t)((b[2 * i] << 8) | b[2 * i + 1]);
    }
    s->ax = v[0] / ACCEL_LSB_PER_G;
    s->ay = v[1] / ACCEL_LSB_PER_G;
    s->az = v[2] / ACCEL_LSB_PER_G;
    /* v[3] is temperature */
    s->gx = v[4] / GYRO_LSB_PER_DPS - s_gbias[0];
    s->gy = v[5] / GYRO_LSB_PER_DPS - s_gbias[1];
    s->gz = v[6] / GYRO_LSB_PER_DPS - s_gbias[2];
    return ESP_OK;
}

static bool imu_init(void)
{
    uint8_t id = 0;
    if (add_dev(IMU_ADDR, &s_imu) != ESP_OK || !probe_id(s_imu, IMU_WHO_AM_I, &id)) {
        ESP_LOGE(TAG, "IMU not responding at 0x%02X", IMU_ADDR);
        return false;
    }
    ESP_LOGI(TAG, "IMU @0x%02X WHO_AM_I=0x%02X", IMU_ADDR, id);

    wr(s_imu, IMU_PWR_MGMT_1, 0x80);              /* reset */
    vTaskDelay(pdMS_TO_TICKS(100));
    wr(s_imu, IMU_PWR_MGMT_1, 0x01);              /* wake, PLL clock */
    vTaskDelay(pdMS_TO_TICKS(50));
    wr(s_imu, IMU_CONFIG, 0x03);                  /* DLPF ~44 Hz */
    wr(s_imu, IMU_SMPLRT_DIV, 9);                 /* 1 kHz / 10 = 100 Hz */
    wr(s_imu, IMU_GYRO_CONFIG, 0x00);             /* +/-250 dps */
    wr(s_imu, IMU_ACCEL_CONFIG, 0x00);            /* +/-2 g */
    vTaskDelay(pdMS_TO_TICKS(100));

    /* Gyro bias: average 200 samples (2 s). Only trusted if the board was
     * actually still (low spread); otherwise fall back to the last good
     * bias saved in flash. The main loop keeps refining it while still. */
    ESP_LOGI(TAG, "Calibrating gyro, keep the IMU still...");
    float sum[3] = { 0 }, sq[3] = { 0 };
    int n = 0;
    imu_sample_t s;
    for (int i = 0; i < 200; i++) {
        if (imu_read(&s) == ESP_OK) {                 /* s_gbias is still 0 here */
            float g[3] = { s.gx, s.gy, s.gz };
            for (int k = 0; k < 3; k++) {
                sum[k] += g[k];
                sq[k] += g[k] * g[k];
            }
            n++;
        }
        vTaskDelay(pdMS_TO_TICKS(LOOP_PERIOD_MS));
    }
    float mean[3] = { 0 }, worst_std = 1e9f;
    if (n > 0) {
        worst_std = 0;
        for (int k = 0; k < 3; k++) {
            mean[k] = sum[k] / n;
            worst_std = fmaxf(worst_std, sqrtf(fmaxf(sq[k] / n - mean[k] * mean[k], 0)));
        }
    }
    float saved[3];
    if (worst_std <= CAL_MAX_STD_DPS) {
        memcpy(s_gbias, mean, sizeof(s_gbias));
        bias_save(s_gbias);
        ESP_LOGI(TAG, "Gyro bias (dps): %.2f %.2f %.2f (calibrated, saved)",
                 s_gbias[0], s_gbias[1], s_gbias[2]);
    } else if (bias_load(saved)) {
        memcpy(s_gbias, saved, sizeof(s_gbias));
        ESP_LOGW(TAG, "IMU moved during calibration (std %.2f dps); using saved bias %.2f %.2f %.2f",
                 worst_std, s_gbias[0], s_gbias[1], s_gbias[2]);
    } else {
        memcpy(s_gbias, mean, sizeof(s_gbias));
        ESP_LOGW(TAG, "IMU moved during calibration and no saved bias; will refine when still");
    }
    return true;
}

/* ================= MAX30102 ================= */

static bool max_init(void)
{
    uint8_t id = 0;
    if (add_dev(MAX30102_ADDR, &s_max) != ESP_OK || !probe_id(s_max, MAX_PART_ID, &id)) {
        ESP_LOGE(TAG, "MAX30102 not responding at 0x%02X", MAX30102_ADDR);
        return false;
    }
    ESP_LOGI(TAG, "MAX30102 @0x%02X PART_ID=0x%02X", MAX30102_ADDR, id);

    wr(s_max, MAX_MODE_CONFIG, 0x40);             /* reset */
    for (int i = 0; i < 20; i++) {
        uint8_t m = 0x40;
        vTaskDelay(pdMS_TO_TICKS(5));
        if (rd(s_max, MAX_MODE_CONFIG, &m, 1) == ESP_OK && !(m & 0x40)) {
            break;
        }
    }
    wr(s_max, MAX_FIFO_CONFIG, 0x5F);             /* avg 4, rollover on, A_FULL=15 */
    wr(s_max, MAX_SPO2_CONFIG, 0x2F);             /* 4096 nA range, 400 sps, 411 us */
    wr(s_max, MAX_LED1_PA, 0x00);                 /* red off (only IR is used) */
    wr(s_max, MAX_LED2_PA, AGC_LED_START);        /* IR, then auto-gain */
    wr(s_max, MAX_FIFO_WR_PTR, 0);
    wr(s_max, MAX_OVF_COUNTER, 0);
    wr(s_max, MAX_FIFO_RD_PTR, 0);
    wr(s_max, MAX_MODE_CONFIG, 0x03);             /* SpO2 mode: red + IR */
    return true;
}

static hr_t s_hr;
static act_t s_act;
static float s_acc[3] = { 0, 0, 1 };      /* latest accelerometer reading (g) */
static uint8_t s_led = AGC_LED_START;
static uint32_t s_agc_sum, s_agc_n;

/* Proportional LED auto-gain on the average IR level. */
static void agc_update(uint32_t ir)
{
    s_agc_sum += ir;
    if (++s_agc_n < AGC_EVERY) {
        return;
    }
    uint32_t mean = s_agc_sum / s_agc_n;
    s_agc_sum = s_agc_n = 0;
    if (mean >= AGC_LOW && mean <= AGC_HIGH) {
        return;
    }
    float scale = (float)AGC_TARGET / (mean < 100 ? 100 : mean);
    int led = (int)(s_led * scale + 0.5f);
    led = led < AGC_LED_MIN ? AGC_LED_MIN : led > AGC_LED_MAX ? AGC_LED_MAX : led;
    if (led != s_led) {
        s_led = (uint8_t)led;
        wr(s_max, MAX_LED2_PA, s_led);
        hr_settle(&s_hr);                         /* LED step = signal step: restart filters */
        ESP_LOGD(TAG, "IR LED 0x%02X (mean %lu)", s_led, (unsigned long)mean);
    }
}

/* Drain the FIFO; returns the latest raw IR value (or the previous one). */
static uint32_t max_poll(uint32_t last_ir, bool moving)
{
    uint8_t wp = 0, rp = 0;
    if (rd(s_max, MAX_FIFO_WR_PTR, &wp, 1) != ESP_OK ||
        rd(s_max, MAX_FIFO_RD_PTR, &rp, 1) != ESP_OK) {
        return last_ir;
    }
    int n = (wp - rp) & 0x1F;
    if (n == 0) {
        return last_ir;
    }
    uint8_t buf[32 * 6];
    if (rd(s_max, MAX_FIFO_DATA, buf, n * 6) != ESP_OK) {
        return last_ir;
    }
    for (int i = 0; i < n; i++) {
        const uint8_t *p = &buf[i * 6 + 3];       /* bytes 0-2 red, 3-5 IR */
        uint32_t ir = (((uint32_t)p[0] << 16) | (p[1] << 8) | p[2]) & 0x3FFFF;
#ifdef RAW_IR_DUMP
        /* Debug build: one line per 100 Hz sample, for tools/hr_replay.c */
        printf("r:%lu,%d,%d,%.3f,%.3f,%.3f,%d\n", (unsigned long)ir, moving ? 1 : 0, s_led,
               s_acc[0], s_acc[1], s_acc[2], s_act.cadence);
#endif
        hr_push(&s_hr, ir, s_acc[0], s_acc[1], s_acc[2], s_act.cadence, moving);
        agc_update(ir);
        last_ir = ir;
    }
    return last_ir;
}

/* ================= Output (USB serial + BLE) ================= */

/* Latest values, written by the 100 Hz sensor loop, read by the output task. */
typedef struct {
    float yaw, pitch, roll, bpm, pulse, ir_k;
    int quality;
    bool contact, motion;
    uint32_t steps;
    int activity, cadence;
} snapshot_t;

static snapshot_t s_snap;
static portMUX_TYPE s_snap_lock = portMUX_INITIALIZER_UNLOCKED;

/*
 * Runs at a lower priority than the sensor loop, so a slow USB write
 * (or no USB host at all on battery) never delays sensor sampling.
 */
static void output_task(void *arg)
{
    char line[160];
    TickType_t wake = xTaskGetTickCount();
    for (uint32_t n = 0;; n++) {
        vTaskDelayUntil(&wake, pdMS_TO_TICKS(LOOP_PERIOD_MS * PRINT_EVERY));
        taskENTER_CRITICAL(&s_snap_lock);
        snapshot_t s = s_snap;
        taskEXIT_CRITICAL(&s_snap_lock);

        int len = snprintf(line, sizeof(line),
                           "yaw:%.1f,pitch:%.1f,roll:%.1f,bpm:%.0f,pulse:%.1f,ir_k:%.1f,q:%d,mot:%d,"
                           "steps:%lu,act:%d,spm:%d\n",
                           s.yaw, s.pitch, s.roll, s.bpm, s.pulse, s.ir_k, s.quality, s.motion,
                           (unsigned long)s.steps, s.activity, s.cadence);
        ble_send_line(line, len);
        if (n % (1000 / (LOOP_PERIOD_MS * PRINT_EVERY)) == 0) {   /* 1 Hz */
            ble_send_hr((uint8_t)(s.bpm + 0.5f), s.contact);
        }
        /* LED on while a heart rate is locked. */
        gpio_set_level(LED_GPIO, s.bpm > 0 ? 0 : 1);
#ifndef RAW_IR_DUMP
        fputs(line, stdout);
#endif
    }
}

/* ================= Main ================= */

void app_main(void)
{
    esp_log_level_set("i2c.master", ESP_LOG_NONE);
    vTaskPrioritySet(NULL, 5);                    /* sensor loop outranks output */

    gpio_config_t io = { .pin_bit_mask = 1ULL << LED_GPIO, .mode = GPIO_MODE_OUTPUT };
    ESP_ERROR_CHECK(gpio_config(&io));
    gpio_set_level(LED_GPIO, 1);

    i2c_master_bus_config_t bus_cfg = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = I2C_SDA_GPIO,
        .scl_io_num = I2C_SCL_GPIO,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    ESP_ERROR_CHECK(i2c_new_master_bus(&bus_cfg, &s_bus));

    vTaskDelay(pdMS_TO_TICKS(2000));              /* let the serial monitor attach */
    esp_err_t nerr = nvs_flash_init();            /* gyro bias + BLE calibration live here */
    if (nerr == ESP_ERR_NVS_NO_FREE_PAGES || nerr == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        nerr = nvs_flash_init();
    }
    ESP_ERROR_CHECK(nerr);
    hr_init(&s_hr);
    act_init(&s_act);
    bool imu_ok = imu_init();
    bool max_ok = max_init();
    ble_init(BLE_NAME);
    ESP_LOGI(TAG, "Streaming: yaw,pitch,roll,bpm,pulse,ir_k,q,mot,steps,act,spm");
    xTaskCreate(output_task, "output", 4096, NULL, 2, NULL);

    float roll = 0, pitch = 0, yaw = 0;
    float motion_level = 0;                       /* >1 = moving; decays over ~0.3 s */
    int still_count = 0;                          /* consecutive still samples */
    float saved_bias[3];
    memcpy(saved_bias, s_gbias, sizeof(saved_bias));
    int64_t last_bias_save = esp_timer_get_time();
    bool angles_seeded = false;
    uint32_t ir = 0;
    int64_t t_prev = esp_timer_get_time();
    TickType_t wake = xTaskGetTickCount();

    for (;;) {
        vTaskDelayUntil(&wake, pdMS_TO_TICKS(LOOP_PERIOD_MS));
        int64_t t_now = esp_timer_get_time();
        float dt = (t_now - t_prev) / 1e6f;
        t_prev = t_now;

        imu_sample_t s;
        if (imu_ok && imu_read(&s) == ESP_OK) {
            float roll_acc = atan2f(s.ay, s.az) * RAD2DEG;
            float pitch_acc = atan2f(-s.ax, sqrtf(s.ay * s.ay + s.az * s.az)) * RAD2DEG;
            if (!angles_seeded) {
                roll = roll_acc;
                pitch = pitch_acc;
                angles_seeded = true;
            }
            roll = COMP_ALPHA * (roll + s.gx * dt) + (1 - COMP_ALPHA) * roll_acc;
            pitch = COMP_ALPHA * (pitch + s.gy * dt) + (1 - COMP_ALPHA) * pitch_acc;

            /* Stillness: tiny rotation on every axis and a steady 1 g. */
            float accel_mag = sqrtf(s.ax * s.ax + s.ay * s.ay + s.az * s.az);
            bool still_now = fabsf(s.gx) < STILL_GYRO_DPS && fabsf(s.gy) < STILL_GYRO_DPS &&
                             fabsf(s.gz) < STILL_GYRO_DPS && fabsf(accel_mag - 1.0f) < STILL_ACCEL_G;
            still_count = still_now ? still_count + 1 : 0;
            bool still = still_count >= STILL_SAMPLES;

            if (still) {
                /* Whatever the gyro reads now is bias: learn it slowly, and
                 * don't integrate it into yaw (this is what stops drift at rest). */
                s_gbias[0] += BIAS_LEARN_RATE * s.gx;
                s_gbias[1] += BIAS_LEARN_RATE * s.gy;
                s_gbias[2] += BIAS_LEARN_RATE * s.gz;
            } else {
                /* Heading rate from all three gyro axes (ZYX Euler kinematics),
                 * correct even when the board is tilted, e.g. on a raised wrist. */
                float r = roll / RAD2DEG, p = pitch / RAD2DEG;
                float cp = fmaxf(fabsf(cosf(p)), 0.1f);
                yaw += (s.gy * sinf(r) + s.gz * cosf(r)) / cp * dt;
            }
            if (ble_take_zero_yaw_request()) yaw = 0;
            if (yaw > 180) yaw -= 360;
            if (yaw < -180) yaw += 360;

            /* Persist a refined bias occasionally (flash writes are slow-ish). */
            if (still && t_now - last_bias_save > (int64_t)BIAS_SAVE_MS * 1000) {
                float d = fmaxf(fmaxf(fabsf(s_gbias[0] - saved_bias[0]),
                                      fabsf(s_gbias[1] - saved_bias[1])),
                                fabsf(s_gbias[2] - saved_bias[2]));
                if (d > BIAS_SAVE_DELTA) {
                    bias_save(s_gbias);
                    memcpy(saved_bias, s_gbias, sizeof(saved_bias));
                    ESP_LOGI(TAG, "Gyro bias refined to %.2f %.2f %.2f (saved)",
                             s_gbias[0], s_gbias[1], s_gbias[2]);
                }
                last_bias_save = t_now;
            }

            /* Movement = fast rotation or acceleration away from 1 g. */
            float gyro = sqrtf(s.gx * s.gx + s.gy * s.gy + s.gz * s.gz);
            float accel = fabsf(accel_mag - 1.0f);
            float level = fmaxf(gyro / MOTION_GYRO_DPS, accel / MOTION_ACCEL_G);
            act_push(&s_act, s.ax, s.ay, s.az, gyro);
            s_acc[0] = s.ax;
            s_acc[1] = s.ay;
            s_acc[2] = s.az;
            motion_level = fmaxf(level, motion_level * 0.97f);
        }

        if (max_ok) {
            ir = max_poll(ir, motion_level > 1.0f);
        }

        taskENTER_CRITICAL(&s_snap_lock);
        s_snap = (snapshot_t){
            .yaw = yaw, .pitch = pitch, .roll = roll,
            .bpm = s_hr.bpm, .pulse = s_hr.pulse, .ir_k = ir / 1000.0f,
            .quality = s_hr.quality, .contact = s_hr.contact,
            .motion = motion_level > 1.0f || s_hr.motion,
            .steps = s_act.steps, .activity = s_act.activity, .cadence = s_act.cadence,
        };
        taskEXIT_CRITICAL(&s_snap_lock);
    }
}
