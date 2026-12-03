/*
 * BLE peripheral: Nordic UART Service (text stream) + Heart Rate Service.
 */
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Start the BLE stack and advertise under `name`. */
void ble_init(const char *name);

/* Notify the UART TX characteristic (split into MTU-sized pieces). */
void ble_send_line(const char *line, size_t len);

/* Notify the standard Heart Rate Measurement characteristic. */
void ble_send_hr(uint8_t bpm, bool contact);

/* True once per "z" written to the UART RX characteristic. */
bool ble_take_zero_yaw_request(void);
