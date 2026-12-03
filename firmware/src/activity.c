#include "activity.h"

#include <math.h>
#include <string.h>

#define STEP_MIN_G      0.07f               /* smallest bump that can be a step */
#define STEP_REL        0.3f                /* ... and at least this fraction of recent bumps */
#define GAP_MIN         (ACT_FS * 28 / 100) /* 0.28 s -> max ~214 steps/min */
#define GAP_MAX         (ACT_FS * 2)        /* 2 s: longer pause ends a rhythm */
#define CONFIRM_STEPS   5                   /* regular steps before counting starts */
#define EARLY           0.6f                /* bump before 0.6x the usual interval = ripple */
#define LATE            1.6f                /* gap over 1.6x the usual interval = rhythm broken */
#define SLOWEST_GAP     (ACT_FS * 85 / 100) /* 0.85 s = 70 steps/min: slower "rhythms" are arm swings */
#define RUN_CADENCE     140                 /* steps/min at or above = running */
#define STILL_STD_G     0.015f
#define STILL_GYRO_DPS  5.0f
#define ACT_HOLD        (ACT_FS * 3 / 2)    /* a new activity must last 1.5 s */

void act_init(act_t *a)
{
    memset(a, 0, sizeof(*a));
    /* RBJ Butterworth low-pass, 3 Hz at 100 Hz: keeps the step bump, drops jitter. */
    float w0 = 2.0f * 3.14159265f * 3.0f / ACT_FS;
    float c = cosf(w0), alpha = sinf(w0) / (2.0f * 0.70710678f), a0 = 1.0f + alpha;
    a->b0 = (1.0f - c) / 2.0f / a0;
    a->b1 = (1.0f - c) / a0;
    a->b2 = a->b0;
    a->a1 = -2.0f * c / a0;
    a->a2 = (1.0f - alpha) / a0;
}

static uint32_t median_gap(const act_t *a)
{
    uint32_t s[4];
    int n = a->ngaps;
    memcpy(s, a->gaps, sizeof(s));
    for (int i = 1; i < n; i++) {
        uint32_t k = s[i];
        int j = i - 1;
        while (j >= 0 && s[j] > k) {
            s[j + 1] = s[j];
            j--;
        }
        s[j + 1] = k;
    }
    return (n % 2) ? s[n / 2] : (s[n / 2 - 1] + s[n / 2]) / 2;
}

static void restart_rhythm(act_t *a)
{
    a->walking = false;
    a->pending = 1;          /* the current bump is the first step of a new rhythm */
    a->ngaps = a->gi = 0;
}

static void count_step(act_t *a, uint32_t gap)
{
    a->gaps[a->gi] = gap;
    a->gi = (a->gi + 1) % 4;
    if (a->ngaps < 4) {
        a->ngaps++;
    }
    if (a->walking) {
        a->steps++;
    } else if (++a->pending >= CONFIRM_STEPS) {
        a->walking = true;
        a->steps += a->pending;              /* credit the held-back steps */
    }
}

/* A bump (local maximum) of height `val` at sample `peak`. */
static void on_bump(act_t *a, uint32_t peak, float val)
{
    uint32_t gap = peak - a->last_peak;

    if (a->last_peak != 0 && gap < GAP_MIN) {
        /* Too soon for a new step: if bigger, it's the true peak of this step. */
        if (val > a->last_val) {
            a->last_peak = peak;
            a->last_val = val;
        }
        return;
    }
    if (a->last_peak == 0 || gap > GAP_MAX) {
        restart_rhythm(a);                   /* first bump after a pause */
    } else if (a->ngaps > 0 && gap < EARLY * median_gap(a)) {
        if (median_gap(a) <= SLOWEST_GAP) {
            return;                          /* ripple inside a step: ignore, keep rhythm */
        }
        /* The "rhythm" is slower than anyone walks, and a bump sits in the
         * middle: we were locked onto arm swings (one per two steps).
         * Switch to the real step rhythm. */
        a->ngaps = a->gi = 0;
        count_step(a, gap);
    } else if (a->ngaps > 0 && gap > LATE * median_gap(a)) {
        restart_rhythm(a);                   /* rhythm broken (stopped, turned, stumbled) */
    } else {
        count_step(a, gap);
    }
    a->last_peak = peak;
    a->last_val = val;
}

void act_push(act_t *a, float ax, float ay, float az, float gyro_dps)
{
    float mag = sqrtf(ax * ax + ay * ay + az * az);
    if (!a->init) {
        a->dc = mag;
        a->init = true;
    }
    a->dc += 0.01f * (mag - a->dc);           /* gravity + slow posture changes */
    float dev = mag - a->dc;
    float x = a->b0 * dev + a->z1;            /* 3 Hz low-pass */
    a->z1 = a->b1 * dev - a->a1 * x + a->z2;
    a->z2 = a->b2 * dev - a->a2 * x;
    a->n++;

    /* --- steps --- */
    a->env = fmaxf(fabsf(x), a->env * 0.995f);
    if (a->prev > a->prev2 && a->prev >= x && a->prev > fmaxf(STEP_MIN_G, STEP_REL * a->env)) {
        on_bump(a, a->n - 1, a->prev);
    }
    a->prev2 = a->prev;
    a->prev = x;
    if (a->last_peak != 0 && a->n - a->last_peak > GAP_MAX) {
        a->walking = false;
        a->pending = 0;
        a->ngaps = 0;
    }
    a->cadence = (a->walking && a->ngaps > 0) ? (int)(60.0f * ACT_FS / median_gap(a) + 0.5f) : 0;

    /* --- activity --- */
    a->var = 0.98f * a->var + 0.02f * dev * dev;
    a->gyro_avg = 0.98f * a->gyro_avg + 0.02f * gyro_dps;
    int now;
    if (a->walking) {
        now = a->cadence >= RUN_CADENCE ? ACT_RUNNING : ACT_WALKING;
    } else if (sqrtf(a->var) < STILL_STD_G && a->gyro_avg < STILL_GYRO_DPS) {
        now = ACT_STILL;
    } else {
        now = ACT_MOVING;
    }
    if (now == a->cand) {
        if (++a->hold >= ACT_HOLD) {
            a->activity = now;
        }
    } else {
        a->cand = now;
        a->hold = 0;
    }
}
