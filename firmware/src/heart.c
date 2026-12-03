#include "heart.h"

#include <math.h>
#include <string.h>

#define HR_PI          3.14159265f
#define HR_BPM_MIN     40
#define HR_BPM_MAX     200
#define LAG_MIN        (HR_FS_A * 60 / HR_BPM_MAX)   /* 15 */
#define LAG_MAX        (HR_FS_A * 60 / HR_BPM_MIN)   /* 75 */
#define SETTLE_SAMPLES (2 * HR_FS)                    /* 2 s */
#define HOLD_SAMPLES   (8 * HR_FS)                    /* drop BPM after 8 s without a good window */
#define OUTLIER_BPM    20.0f
#define OUTLIER_BPM_MOVING 15.0f
#ifndef ANC_MU
#define ANC_MU 0.02f      /* adaptive-filter step size (normalized LMS) */
#endif
#ifndef ANC_MIN_POWER
#define ANC_MIN_POWER 1e-5f      /* adapt only when the accelerometer actually moves */
#endif
#ifndef CADENCE_BAND
#define CADENCE_BAND 6.0f       /* BPM: candidates this close to step-related rates are suspect */
#endif
#ifndef CADENCE_PENALTY
#define CADENCE_PENALTY 0.25f
#endif
#ifndef TRACK_BPM
#define TRACK_BPM 15.0f      /* how strongly to favour the previous heart rate */
#endif

/* RBJ cookbook 2nd-order Butterworth (Q = 0.707). */
static void biquad_design(hr_biquad_t *b, bool highpass, float fc)
{
    float w0 = 2.0f * HR_PI * fc / HR_FS;
    float c = cosf(w0), alpha = sinf(w0) / (2.0f * 0.70710678f);
    float a0 = 1.0f + alpha;
    if (highpass) {
        b->b0 = (1.0f + c) / 2.0f / a0;
        b->b1 = -(1.0f + c) / a0;
    } else {
        b->b0 = (1.0f - c) / 2.0f / a0;
        b->b1 = (1.0f - c) / a0;
    }
    b->b2 = b->b0;
    b->a1 = -2.0f * c / a0;
    b->a2 = (1.0f - alpha) / a0;
    b->z1 = b->z2 = 0.0f;
}

static float biquad_run(hr_biquad_t *b, float x)
{
    float y = b->b0 * x + b->z1;
    b->z1 = b->b1 * x - b->a1 * y + b->z2;
    b->z2 = b->b2 * x - b->a2 * y;
    return y;
}

static void restart_filters(hr_t *h)
{
    /* 4th-order high-pass at 0.6 Hz strongly rejects breathing (~0.25 Hz)
     * and slow pressure drift, which on the wrist can be larger than the pulse. */
    biquad_design(&h->hp, true, 0.6f);
    biquad_design(&h->hp2, true, 0.6f);
    biquad_design(&h->lp, false, 4.0f);   /* 240 BPM */
    for (int k = 0; k < 3; k++) {
        biquad_design(&h->ahp[k], true, 0.6f);
        biquad_design(&h->ahp2[k], true, 0.6f);
        biquad_design(&h->alp[k], false, 4.0f);
    }
    memset(h->anc_w, 0, sizeof(h->anc_w));
    memset(h->anc_r, 0, sizeof(h->anc_r));
    h->dc_init = false;
    h->env = 0;
    h->pulse = 0;
    h->head = h->filled = 0;
    h->settle = SETTLE_SAMPLES;
    h->moved = false;
}

/* Clear everything except the settings. */
static void reset_state(hr_t *h)
{
    bool anc = h->use_anc, cad = h->use_cadence, gate = h->gate_motion;
    memset(h, 0, sizeof(*h));
    h->use_anc = anc;
    h->use_cadence = cad;
    h->gate_motion = gate;
    restart_filters(h);
}

void hr_init(hr_t *h)
{
    h->use_anc = true;
    h->use_cadence = true;
    h->gate_motion = false;
    reset_state(h);
}

void hr_settle(hr_t *h)
{
    restart_filters(h);
}

static float median(const float *v, int n)
{
    float s[HR_MEDIAN];
    memcpy(s, v, n * sizeof(float));
    for (int i = 1; i < n; i++) {             /* insertion sort, n <= 5 */
        float k = s[i];
        int j = i - 1;
        while (j >= 0 && s[j] > k) {
            s[j + 1] = s[j];
            j--;
        }
        s[j + 1] = k;
    }
    return (n % 2) ? s[n / 2] : 0.5f * (s[n / 2 - 1] + s[n / 2]);
}

/* Estimate the beat period from the last HR_WIN samples. */
static void estimate(hr_t *h)
{
    if (h->filled < HR_WIN) {
        return;
    }
    h->motion = h->moved;
    if (h->moved && h->gate_motion) {
        h->quality = 0;
        return;
    }

    /* Oldest-to-newest copy with the mean removed. */
    float *x = h->work, mean = 0;
    for (int i = 0; i < HR_WIN; i++) {
        x[i] = h->ring[(h->head + i) % HR_WIN];
        mean += x[i];
    }
    mean /= HR_WIN;
    float r0 = 0;
    for (int i = 0; i < HR_WIN; i++) {
        x[i] -= mean;
        r0 += x[i] * x[i];
    }
    if (r0 <= 1e-6f) {
        h->quality = 0;
        return;
    }

    /* Normalized, unbiased autocorrelation for lags LAG_MIN-1 .. 2*LAG_MAX+1
     * (the upper half is only used for the two-beat check below). */
    float rho[2 * LAG_MAX + 2];
    float rmax = -1;
    for (int L = LAG_MIN - 1; L <= 2 * LAG_MAX + 1; L++) {
        float s = 0;
        for (int i = 0; i + L < HR_WIN; i++) {
            s += x[i] * x[i + L];
        }
        rho[L] = (s / r0) * ((float)HR_WIN / (HR_WIN - L));
        if (L >= LAG_MIN && L <= LAG_MAX && rho[L] > rmax) {
            rmax = rho[L];
        }
    }

    /* Score every local peak. While walking, rates at the step frequency
     * (or half/double: arm swing) are probably motion, not heartbeats.
     * Once we have a heart rate, candidates near it are favoured, because
     * the heart can't jump tens of BPM from one second to the next. */
    float score[LAG_MAX + 1];
    float smax = -1;
    float prev = (h->bpm > 0) ? h->bpm : 0;
    for (int L = LAG_MIN; L <= LAG_MAX; L++) {
        score[L] = -1;
        if (!(rho[L] >= rho[L - 1] && rho[L] >= rho[L + 1] && rho[L] > 0)) {
            continue;
        }
        float bpm = 60.0f * HR_FS_A / L, sc = rho[L];
        if (h->use_cadence && h->moved && h->cadence > 0) {
            float c = (float)h->cadence;
            if (fabsf(bpm - c) < CADENCE_BAND || fabsf(bpm - c / 2) < CADENCE_BAND ||
                fabsf(bpm - 2 * c) < CADENCE_BAND) {
                sc *= CADENCE_PENALTY;
            }
        }
        if (prev > 0) {                      /* tie-breaker, not a lock */
            float d = (bpm - prev) / TRACK_BPM;
            sc *= 0.7f + 0.3f * expf(-d * d);
        }
        score[L] = sc;
        smax = fmaxf(smax, sc);
    }
    /* Shortest lag scoring close to the best: avoids locking onto 2x the
     * period (half the heart rate). */
    int best = -1;
    for (int L = LAG_MIN; L <= LAG_MAX; L++) {
        if (score[L] > 0 && score[L] >= 0.85f * smax) {
            best = L;
            break;
        }
    }
    if (best < 0 || rmax <= 0) {
        h->quality = 0;
        return;
    }
    /* Never settle on a multiple of the period: if the signal also repeats
     * strongly at half this lag, that shorter lag is the real beat. */
    for (int pass = 0; pass < 2; pass++) {
        int half = (best + 1) / 2, found = -1;
        for (int L = half - 2; L <= half + 2; L++) {
            if (L >= LAG_MIN && rho[L] >= rho[L - 1] && rho[L] >= rho[L + 1] &&
                rho[L] >= 0.7f * rho[best] && (found < 0 || rho[L] > rho[found])) {
                found = L;
            }
        }
        if (found < 0) {
            break;
        }
        best = found;
    }

    /* Parabolic interpolation for sub-sample period. */
    float ym = rho[best - 1], y0 = rho[best], yp = rho[best + 1];
    float den = ym - 2.0f * y0 + yp;
    float lag = best + ((fabsf(den) > 1e-6f) ? 0.5f * (ym - yp) / den : 0.0f);

    /* Two-beat check: a real pulse repeats, so it also matches itself two
     * periods later. Band-limited noise can look periodic over one lag but
     * not over two. Quality = geometric mean of both correlations. */
    int L2 = (int)(2.0f * lag + 0.5f);
    float r2 = fmaxf(fmaxf(rho[L2 - 1], rho[L2]), rho[L2 + 1]);
    float q = sqrtf(fmaxf(y0, 0.0f) * fmaxf(r2, 0.0f));
    h->quality = (int)(fminf(q, 1.0f) * 100.0f + 0.5f);
    if (h->quality < (h->moved ? HR_MIN_QUALITY_MOVING : HR_MIN_QUALITY)) {
        return;
    }
    float est = 60.0f * HR_FS_A / lag;

    /* Reject sudden jumps unless they persist. While moving, artifacts make
     * wrong jumps likelier, so the limit is tighter and must hold longer. */
    float limit = h->moved ? OUTLIER_BPM_MOVING : OUTLIER_BPM;
    int persist = h->moved ? 5 : 3;
    if (h->hist_n >= 3 && fabsf(est - median(h->hist, h->hist_n)) > limit) {
        if (++h->rejects < persist) {
            return;
        }
        h->hist_n = 0;
    }
    h->rejects = 0;
    h->hist[h->hist_i] = est;
    h->hist_i = (h->hist_i + 1) % HR_MEDIAN;
    if (h->hist_n < HR_MEDIAN) {
        h->hist_n++;
    }
    h->bpm = median(h->hist, h->hist_n);
    h->since_good = 0;
}

/* Normalized LMS: predict the motion part of the pulse signal from the last
 * few accelerometer samples and subtract it. Adapts only while moving. */
static float cancel_motion(hr_t *h, float x, const float acc[3])
{
    float power = 0, predicted = 0;
    for (int k = 0; k < 3; k++) {
        memmove(&h->anc_r[k][1], &h->anc_r[k][0], (HR_ANC_TAPS - 1) * sizeof(float));
        h->anc_r[k][0] = acc[k];
        for (int t = 0; t < HR_ANC_TAPS; t++) {
            predicted += h->anc_w[k][t] * h->anc_r[k][t];
            power += h->anc_r[k][t] * h->anc_r[k][t];
        }
    }
    float e = x - predicted;
    if (power > ANC_MIN_POWER) {
        float g = ANC_MU * e / (power + 1e-6f);
        for (int k = 0; k < 3; k++) {
            for (int t = 0; t < HR_ANC_TAPS; t++) {
                h->anc_w[k][t] += g * h->anc_r[k][t];
            }
        }
    }
    return e;
}

void hr_push(hr_t *h, uint32_t ir, float ax, float ay, float az, int cadence, bool moving)
{
    bool contact = ir > HR_CONTACT_MIN;
    if (contact != h->contact) {
        reset_state(h);
        h->contact = contact;
    }
    if (!contact) {
        return;
    }

    /* Remove the large, slow baseline, invert (more blood = less IR), band-pass. */
    if (!h->dc_init) {
        h->dc = (float)ir;
        h->dc_init = true;
    }
    h->dc += 0.01f * ((float)ir - h->dc);
    float x = h->dc - (float)ir;
    x = biquad_run(&h->lp, biquad_run(&h->hp2, biquad_run(&h->hp, x)));

    /* Same band-pass on the accelerometer, then cancel the motion part. */
    float acc_in[3] = { ax, ay, az }, acc[3];
    for (int k = 0; k < 3; k++) {
        acc[k] = biquad_run(&h->alp[k], biquad_run(&h->ahp2[k], biquad_run(&h->ahp[k], acc_in[k])));
    }
    if (h->use_anc) {
        x = cancel_motion(h, x, acc);
    }
    h->cadence = cadence;

    h->env = fmaxf(fabsf(x), h->env * 0.995f);
    h->pulse = (h->env > 1e-3f) ? 50.0f * x / h->env : 0.0f;

    h->since_good++;
    if (h->since_good > HOLD_SAMPLES) {
        h->bpm = 0;
        h->hist_n = 0;
    }
    if (h->settle > 0) {
        h->settle--;
        return;
    }

    if (moving) {
        h->moved = true;
    }
    h->n++;
    if (h->n % HR_DECIM == 0) {
        h->ring[h->head] = x;
        h->head = (h->head + 1) % HR_WIN;
        if (h->filled < HR_WIN) {
            h->filled++;
        }
    }
    if (h->n % HR_FS == 0) {            /* once per second */
        estimate(h);
        h->moved = false;
    }
}
