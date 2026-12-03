/*
 * BLE peripheral built on NimBLE.
 *
 *   Nordic UART Service  6E400001-B5A3-F393-E0A9-E50E24DCCA9E
 *     RX 6E400002  write   "z" = zero yaw
 *     TX 6E400003  notify  same "yaw:..,pitch:..,..\n" lines as USB serial
 *   Heart Rate Service   0x180D
 *     0x2A37 Heart Rate Measurement  notify, 1 Hz
 *     0x2A38 Body Sensor Location    read (finger)
 */
#include "ble.h"

#include <string.h>

#include "esp_bt.h"
#include "esp_log.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "nvs_flash.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

static const char *TAG = "ble";

/* 128-bit UUIDs are stored little-endian. */
#define NUS_UUID(b) BLE_UUID128_INIT(0x9e, 0xca, 0xdc, 0x24, 0x0e, 0xe5, 0xa9, 0xe0, \
                                     0x93, 0xf3, 0xa3, 0xb5, (b), 0x00, 0x40, 0x6e)
static const ble_uuid128_t NUS_SVC = NUS_UUID(0x01);
static const ble_uuid128_t NUS_RX = NUS_UUID(0x02);
static const ble_uuid128_t NUS_TX = NUS_UUID(0x03);

#define HRS_SVC_UUID   0x180D
#define HRS_MEAS_UUID  0x2A37
#define HRS_LOC_UUID   0x2A38
#define HRS_LOC_FINGER 3

/*
 * Link-stability settings.
 * Connection interval 30-50 ms easily carries 25 lines/s, and a 6 s
 * supervision timeout rides out brief blockage (e.g. the wrist turning
 * away from the phone) instead of dropping the link after the default ~2 s.
 * These fit Apple's accessory rules (interval >= 15 ms, max >= min + 15 ms,
 * timeout 2-6 s).
 */
#define CONN_ITVL_MIN     24    /* x1.25 ms = 30 ms */
#define CONN_ITVL_MAX     40    /* x1.25 ms = 50 ms */
#define CONN_LATENCY      0
#define CONN_TIMEOUT      600   /* x10 ms = 6 s */
#define BLE_TX_POWER      ESP_PWR_LVL_P18   /* +18 dBm (default is about +9) */

static void request_stable_params(uint16_t conn)
{
    struct ble_gap_upd_params p = {
        .itvl_min = CONN_ITVL_MIN,
        .itvl_max = CONN_ITVL_MAX,
        .latency = CONN_LATENCY,
        .supervision_timeout = CONN_TIMEOUT,
    };
    int rc = ble_gap_update_params(conn, &p);
    if (rc != 0) {
        ESP_LOGW(TAG, "conn param update rc=%d", rc);
    }
}

static uint16_t s_tx_handle;
static uint16_t s_hr_handle;
static volatile uint16_t s_conn = BLE_HS_CONN_HANDLE_NONE;
static volatile bool s_tx_sub;
static volatile bool s_hr_sub;
static volatile bool s_zero_req;
static uint8_t s_own_addr_type;

static int chr_access(uint16_t conn, uint16_t attr, struct ble_gatt_access_ctxt *ctxt, void *arg)
{
    if (ctxt->op == BLE_GATT_ACCESS_OP_WRITE_CHR) {
        uint8_t buf[8] = { 0 };
        uint16_t len = 0;
        ble_hs_mbuf_to_flat(ctxt->om, buf, sizeof(buf), &len);
        if (len > 0 && (buf[0] == 'z' || buf[0] == 'Z')) {
            s_zero_req = true;
        }
        return 0;
    }
    if (ctxt->op == BLE_GATT_ACCESS_OP_READ_CHR) {
        uint8_t loc = HRS_LOC_FINGER;
        return os_mbuf_append(ctxt->om, &loc, 1) == 0 ? 0 : BLE_ATT_ERR_INSUFFICIENT_RES;
    }
    return 0;
}

static const struct ble_gatt_svc_def s_svcs[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &NUS_SVC.u,
        .characteristics = (struct ble_gatt_chr_def[]) {
            { .uuid = &NUS_RX.u, .access_cb = chr_access,
              .flags = BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_WRITE_NO_RSP },
            { .uuid = &NUS_TX.u, .access_cb = chr_access, .val_handle = &s_tx_handle,
              .flags = BLE_GATT_CHR_F_NOTIFY },
            { 0 },
        },
    },
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = BLE_UUID16_DECLARE(HRS_SVC_UUID),
        .characteristics = (struct ble_gatt_chr_def[]) {
            { .uuid = BLE_UUID16_DECLARE(HRS_MEAS_UUID), .access_cb = chr_access,
              .val_handle = &s_hr_handle, .flags = BLE_GATT_CHR_F_NOTIFY },
            { .uuid = BLE_UUID16_DECLARE(HRS_LOC_UUID), .access_cb = chr_access,
              .flags = BLE_GATT_CHR_F_READ },
            { 0 },
        },
    },
    { 0 },
};

static int gap_event(struct ble_gap_event *e, void *arg);

static void advertise(void)
{
    /* Advertising packet: flags, name, Heart Rate service. */
    const char *name = ble_svc_gap_device_name();
    ble_uuid16_t hrs = BLE_UUID16_INIT(HRS_SVC_UUID);
    struct ble_hs_adv_fields f = {
        .flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP,
        .name = (const uint8_t *)name,
        .name_len = strlen(name),
        .name_is_complete = 1,
        .uuids16 = &hrs,
        .num_uuids16 = 1,
        .uuids16_is_complete = 1,
    };
    int rc = ble_gap_adv_set_fields(&f);
    if (rc != 0) {
        ESP_LOGE(TAG, "adv fields rc=%d", rc);
        return;
    }

    /* Scan response: the 128-bit UART service UUID (too big for the main packet). */
    struct ble_hs_adv_fields rsp = {
        .uuids128 = &NUS_SVC,
        .num_uuids128 = 1,
        .uuids128_is_complete = 1,
    };
    ble_gap_adv_rsp_set_fields(&rsp);

    struct ble_gap_adv_params p = {
        .conn_mode = BLE_GAP_CONN_MODE_UND,
        .disc_mode = BLE_GAP_DISC_MODE_GEN,
    };
    rc = ble_gap_adv_start(s_own_addr_type, NULL, BLE_HS_FOREVER, &p, gap_event, NULL);
    if (rc != 0 && rc != BLE_HS_EALREADY) {
        ESP_LOGE(TAG, "adv start rc=%d", rc);
    }
}

static int gap_event(struct ble_gap_event *e, void *arg)
{
    switch (e->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (e->connect.status == 0) {
            s_conn = e->connect.conn_handle;
            ESP_LOGI(TAG, "connected");
            request_stable_params(s_conn);
        } else {
            advertise();
        }
        break;
    case BLE_GAP_EVENT_DISCONNECT:
        s_conn = BLE_HS_CONN_HANDLE_NONE;
        s_tx_sub = false;
        s_hr_sub = false;
        ESP_LOGI(TAG, "disconnected (reason 0x%02X)", e->disconnect.reason);
        advertise();
        break;
    case BLE_GAP_EVENT_ADV_COMPLETE:
        advertise();
        break;
    case BLE_GAP_EVENT_CONN_UPDATE:
        if (e->conn_update.status == 0) {
            struct ble_gap_conn_desc d;
            if (ble_gap_conn_find(e->conn_update.conn_handle, &d) == 0) {
                ESP_LOGI(TAG, "link: interval %.1f ms, timeout %d ms",
                         d.conn_itvl * 1.25f, d.supervision_timeout * 10);
            }
        }
        break;
    case BLE_GAP_EVENT_SUBSCRIBE:
        if (e->subscribe.attr_handle == s_tx_handle) {
            s_tx_sub = e->subscribe.cur_notify;
        } else if (e->subscribe.attr_handle == s_hr_handle) {
            s_hr_sub = e->subscribe.cur_notify;
        }
        break;
    default:
        break;
    }
    return 0;
}

static void on_sync(void)
{
    ble_hs_util_ensure_addr(0);
    ble_hs_id_infer_auto(0, &s_own_addr_type);
    advertise();
    ESP_LOGI(TAG, "advertising as \"%s\"", ble_svc_gap_device_name());
}

static void host_task(void *arg)
{
    nimble_port_run();
    nimble_port_freertos_deinit();
}

void ble_init(const char *name)
{
    esp_err_t err = nvs_flash_init();   /* BLE stores PHY calibration in NVS */
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

    ESP_ERROR_CHECK(nimble_port_init());
    esp_ble_tx_power_set(ESP_BLE_PWR_TYPE_DEFAULT, BLE_TX_POWER);
    esp_ble_tx_power_set(ESP_BLE_PWR_TYPE_ADV, BLE_TX_POWER);
    esp_ble_tx_power_set(ESP_BLE_PWR_TYPE_CONN_HDL0, BLE_TX_POWER);
    ble_hs_cfg.sync_cb = on_sync;

    ble_svc_gap_init();
    ble_svc_gatt_init();
    ESP_ERROR_CHECK(ble_gatts_count_cfg(s_svcs) == 0 ? ESP_OK : ESP_FAIL);
    ESP_ERROR_CHECK(ble_gatts_add_svcs(s_svcs) == 0 ? ESP_OK : ESP_FAIL);
    ble_svc_gap_device_name_set(name);

    nimble_port_freertos_init(host_task);
}

void ble_send_line(const char *line, size_t len)
{
    uint16_t conn = s_conn;
    if (conn == BLE_HS_CONN_HANDLE_NONE || !s_tx_sub) {
        return;
    }
    size_t chunk = ble_att_mtu(conn);
    chunk = chunk > 23 ? chunk - 3 : 20;
    for (size_t off = 0; off < len; off += chunk) {
        size_t n = (len - off < chunk) ? len - off : chunk;
        struct os_mbuf *om = ble_hs_mbuf_from_flat(line + off, n);
        if (om == NULL || ble_gatts_notify_custom(conn, s_tx_handle, om) != 0) {
            return;   /* out of buffers: drop the rest of this line */
        }
    }
}

void ble_send_hr(uint8_t bpm, bool contact)
{
    uint16_t conn = s_conn;
    if (conn == BLE_HS_CONN_HANDLE_NONE || !s_hr_sub) {
        return;
    }
    /* Flags: uint8 BPM, sensor-contact supported (bit 2), detected (bit 1). */
    uint8_t m[2] = { (uint8_t)(contact ? 0x06 : 0x04), bpm };
    struct os_mbuf *om = ble_hs_mbuf_from_flat(m, sizeof(m));
    if (om != NULL) {
        ble_gatts_notify_custom(conn, s_hr_handle, om);
    }
}

bool ble_take_zero_yaw_request(void)
{
    if (!s_zero_req) {
        return false;
    }
    s_zero_req = false;
    return true;
}
