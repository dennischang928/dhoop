/*
 * Desktop test for src/heart.c: synthetic PPG at fingertip-like and
 * wrist-like signal strengths, scored against the known heart rate.
 * Also runs the previous peak-picking detector for comparison.
 *
 *   cc -O2 -o /tmp/hr_sim tools/hr_sim.c -lm && /tmp/hr_sim
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#include "../src/heart.c"

/* ---------- previous detector (peak picking, fixed 50k contact threshold) ---------- */
typedef struct {
    bool finger;
    float dc, lp, prev, env, hist[4], bpm;
    bool rising;
    uint32_t n, last_beat;
    int hist_n, hist_i;
} old_t;

static void old_push(old_t *h, uint32_t ir)
{
    h->n++;
    bool finger = ir > 50000;
    if (finger != h->finger) {
        uint32_t n = h->n;
        *h = (old_t){ .dc = (float)ir, .n = n, .finger = finger };
    }
    if (!finger) return;
    h->dc += 0.015f * ((float)ir - h->dc);
    float ac = h->dc - (float)ir;
    h->lp += 0.25f * (ac - h->lp);
    h->env *= 0.995f;
    if (fabsf(h->lp) > h->env) h->env = fabsf(h->lp);
    float slope = h->lp - h->prev;
    if (h->rising && slope <= 0 && h->prev > 0.5f * h->env) {
        uint32_t beat = h->n - 1, gap = beat - h->last_beat;
        if (h->last_beat == 0 || gap >= 30) {
            if (h->last_beat != 0 && gap <= 200) {
                h->hist[h->hist_i] = 6000.0f / gap;
                h->hist_i = (h->hist_i + 1) % 4;
                if (h->hist_n < 4) h->hist_n++;
                float s = 0;
                for (int i = 0; i < h->hist_n; i++) s += h->hist[i];
                h->bpm = s / h->hist_n;
            }
            h->last_beat = beat;
        }
    }
    h->rising = slope > 0;
    h->prev = h->lp;
    if (h->last_beat && h->n - h->last_beat > 300) { h->bpm = 0; h->hist_n = 0; }
}

/* ---------- signal generator ---------- */
static float gauss(void)
{
    float u = (rand() + 1.0f) / 2147483648.0f, v = (rand() + 1.0f) / 2147483648.0f;
    return sqrtf(-2 * logf(u)) * cosf(2 * HR_PI * v);
}

typedef struct {
    const char *name;
    float dc, amp, noise;   /* raw counts */
    bool motion;            /* arm movement from 25-32 s */
} scenario_t;

static void run(const scenario_t *sc)
{
    static hr_t h;
    old_t o = { 0 };
    hr_init(&h);
    srand(1);

    const int secs = 90;
    float phase = 0, wander = 0;
    int scored = 0, new_ok = 0, old_ok = 0;
    float new_err = 0, old_err = 0;
    int first_new = -1;

    for (int i = 0; i < secs * HR_FS; i++) {
        float t = (float)i / HR_FS;
        float true_bpm = 72 + 4 * sinf(2 * HR_PI * t / 60);     /* slow drift 68-76 */
        phase += true_bpm / 60.0f / HR_FS * (1 + 0.03f * gauss());
        phase -= floorf(phase);
        float beat = expf(-powf((phase - 0.15f) / 0.07f, 2)) + 0.4f * expf(-powf((phase - 0.42f) / 0.1f, 2));

        bool moving = sc->motion && t >= 25 && t < 32;
        wander = 0.97f * wander + (moving ? 0.03f * 25 * sc->amp * gauss() * 4 : 0);
        float ir = sc->dc - sc->amp * beat
                 + 3 * sc->amp * sinf(2 * HR_PI * 0.25f * t)      /* breathing */
                 + wander + sc->noise * gauss();

        hr_push(&h, (uint32_t)fmaxf(ir, 0), 0, 0, 1, 0, moving);
        old_push(&o, (uint32_t)fmaxf(ir, 0));

        if (i % HR_FS == 0 && t >= 15) {                        /* score once per second */
            scored++;
            if (sc->amp == 0) {                                 /* no pulse: any reading is false */
                new_ok += h.bpm > 0;
                old_ok += o.bpm > 0;
                continue;
            }
            if (h.bpm > 0 && fabsf(h.bpm - true_bpm) <= 5) new_ok++;
            if (o.bpm > 0 && fabsf(o.bpm - true_bpm) <= 5) old_ok++;
            new_err += h.bpm > 0 ? fabsf(h.bpm - true_bpm) : 0;
            old_err += o.bpm > 0 ? fabsf(o.bpm - true_bpm) : 0;
        }
        if (first_new < 0 && h.bpm > 0) first_new = (int)t;
    }
    printf("%-34s  new: %3d%% %s (q=%3d)   old: %3d%%\n", sc->name, 100 * new_ok / scored,
           sc->amp == 0 ? "FALSE readings (want 0)" : "within 5 BPM          ", h.quality,
           100 * old_ok / scored);
    (void)first_new; (void)new_err; (void)old_err;
}

int main(void)
{
    const scenario_t sc[] = {
        { "fingertip  (AC 1.0% of DC)", 130000, 1300, 40, false },
        { "wrist      (AC 0.15%)", 130000, 200, 40, false },
        { "wrist weak (AC 0.06%)", 130000, 80, 40, false },
        { "wrist      (AC 0.15%) + arm motion", 130000, 200, 40, true },
        { "wrist, old 7 mA LED (DC 35k)", 35000, 55, 40, false },
        { "no pulse, sensor noise only", 120000, 0, 40, false },
        { "no pulse, noise + motion", 120000, 0, 40, true },
    };
    for (size_t i = 0; i < sizeof(sc) / sizeof(sc[0]); i++) run(&sc[i]);
    return 0;
}
