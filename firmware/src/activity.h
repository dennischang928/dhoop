/*
 * Step counting and activity classification from the accelerometer.
 *
 * Pure C with no ESP-IDF dependencies, so it can be tested on a computer
 * (see tools/act_sim.c).
 *
 * Steps: the accel magnitude (gravity removed, 3 Hz low-pass) bumps once
 * per step. A bump counts only as part of a rhythm: the first 5 regular
 * steps are held back and added together once the rhythm is confirmed, so
 * isolated arm movements (waving, typing, reaching) aren't counted. Bumps that
 * arrive far too early for the current rhythm are treated as ripples.
 *
 * Activity: 0 still, 1 moving (not stepping), 2 walking, 3 running.
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define ACT_FS 100      /* input sample rate (Hz) */

enum { ACT_STILL = 0, ACT_MOVING = 1, ACT_WALKING = 2, ACT_RUNNING = 3 };

typedef struct {
    /* --- outputs --- */
    uint32_t steps;     /* since init */
    int activity;       /* ACT_* */
    int cadence;        /* steps per minute, 0 when not stepping */

    /* --- internal state --- */
    float b0, b1, b2, a1, a2, z1, z2;   /* 3 Hz low-pass */
    float dc, prev, prev2, env, var, gyro_avg, last_val;
    bool init, walking;
    uint32_t n, last_peak;
    uint32_t gaps[4];
    int ngaps, gi, pending;
    int cand, hold;
} act_t;

void act_init(act_t *a);

/* Feed one sample: acceleration in g, rotation speed magnitude in deg/s. */
void act_push(act_t *a, float ax, float ay, float az, float gyro_dps);
