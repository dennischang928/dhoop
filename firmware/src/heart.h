/*
 * Heart-rate estimation from a reflective PPG (MAX30102 IR channel),
 * including while the wearer is moving.
 *
 * Pure C with no ESP-IDF dependencies, so it can also be compiled and
 * tested on a computer (see tools/hr_sim.c).
 *
 * Pipeline, per 100 Hz IR sample:
 *   contact check -> baseline removal -> 0.6-4 Hz band-pass ->
 *   motion-artifact cancellation (adaptive filter, accelerometer as the
 *   noise reference) -> decimate to 50 Hz -> 6 s window ->
 *   autocorrelation once per second -> pick the beat period, avoiding the
 *   step rate and favouring the last heart rate -> median of the last 5.
 *
 * Autocorrelation uses every beat in the window at once, so it keeps
 * working when single beats are buried in noise (typical on the wrist).
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define HR_FS           100     /* input sample rate (Hz) */
#define HR_DECIM        2       /* analysed at 50 Hz */
#define HR_FS_A         (HR_FS / HR_DECIM)
#define HR_WIN          (6 * HR_FS_A)   /* 6 s analysis window */
#define HR_MEDIAN       5
#define HR_CONTACT_MIN  20000u  /* raw IR above this = sensor touching skin */
#define HR_MIN_QUALITY  35      /* weaker windows are not trusted (0-100) */
#define HR_MIN_QUALITY_MOVING 25
#define HR_ANC_TAPS     6       /* adaptive-filter taps per accelerometer axis */

typedef struct {
    float b0, b1, b2, a1, a2, z1, z2;
} hr_biquad_t;

typedef struct {
    /* --- settings (hr_init sets the defaults) --- */
    bool use_anc;       /* subtract motion using the accelerometer (default on) */
    bool use_cadence;   /* avoid heart rates at the step rate (default on) */
    bool gate_motion;   /* old behaviour: skip windows with motion (default off) */

    /* --- outputs --- */
    bool contact;       /* sensor against skin */
    bool motion;        /* last window had movement (artifact removal was active) */
    float bpm;          /* 0 = no reading yet */
    int quality;        /* 0-100, autocorrelation strength of the last window */
    float pulse;        /* filtered waveform scaled to about +/-50, for plotting */

    /* --- internal state --- */
    hr_biquad_t hp, hp2, lp;
    hr_biquad_t ahp[3], ahp2[3], alp[3];   /* same band-pass on each accel axis */
    float anc_w[3][HR_ANC_TAPS], anc_r[3][HR_ANC_TAPS];
    float dc;
    bool dc_init;
    float env;
    float ring[HR_WIN];
    int head, filled;
    int settle;         /* samples to ignore while filters settle */
    uint32_t n;
    bool moved;         /* motion seen during the current 1 s block */
    int cadence;        /* latest steps/min from the step counter */
    uint32_t since_good;
    float hist[HR_MEDIAN];
    int hist_n, hist_i, rejects;
    float work[HR_WIN];
} hr_t;

void hr_init(hr_t *h);

/*
 * Feed one raw IR sample with the matching accelerometer reading (g),
 * the current step cadence (steps/min, 0 if not walking) and whether the
 * IMU considers the wearer to be moving.
 */
void hr_push(hr_t *h, uint32_t ir, float ax, float ay, float az, int cadence, bool moving);

/* Call after changing LED current: restarts filters, keeps the BPM history. */
void hr_settle(hr_t *h);
