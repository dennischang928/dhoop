/*
 * Heart rate while walking: synthetic wrist PPG with motion artifacts that
 * leak in from arm swing and footsteps, plus the matching accelerometer.
 * Compares three versions of src/heart.c:
 *   paused   - previous firmware: skip every window with movement
 *   raw      - no motion handling at all
 *   new      - adaptive cancellation + cadence rejection + tracking
 *
 *   cc -O2 -o /tmp/hr_motion_sim tools/hr_motion_sim.c -lm && /tmp/hr_motion_sim
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#include "../src/heart.c"

static float gauss(void)
{
    float u = (rand() + 1.0f) / 2147483648.0f, v = (rand() + 1.0f) / 2147483648.0f;
    return sqrtf(-2 * logf(u)) * cosf(2 * HR_PI * v);
}

typedef struct {
    const char *name;
    float cadence;        /* steps/min while walking */
    float artifact;       /* motion artifact size, multiples of the pulse size */
    float nonlinear;      /* share of the artifact the accelerometer can't predict linearly */
} walk_t;

static void run(const walk_t *w, int mode)
{
    static hr_t h;
    hr_init(&h);
    h.use_anc = (mode == 2);
    h.use_cadence = (mode == 2);
    h.gate_motion = (mode == 0);
    srand(3);

    const float amp = 200, dc = 125000;       /* wrist pulse: ~0.15% of DC */
    float phase = 0, sphase = 0;
    int scored = 0, ok = 0, shown = 0;
    for (int i = 0; i < 100 * HR_FS; i++) {
        float t = (float)i / HR_FS;
        bool walking = t >= 20 && t < 80;
        /* heart rate: 70 at rest, ramps to 95-110 while walking, recovers after */
        float hr = t < 20 ? 70 : t < 80 ? 70 + 40 * fminf((t - 20) / 40, 1) : 70 + 40 * expf(-(t - 80) / 15);
        phase += hr / 60 / HR_FS * (1 + 0.02f * gauss());
        float p = phase - floorf(phase);
        float beat = expf(-powf((p - 0.15f) / 0.07f, 2)) + 0.4f * expf(-powf((p - 0.42f) / 0.1f, 2));

        float ax = 0, ay = 0, az = 1, art = 0;
        int cad = 0;
        if (walking) {
            sphase += w->cadence / 60 / HR_FS;
            float swing = sinf(HR_PI * sphase);                   /* one swing per 2 steps */
            float step = sinf(2 * HR_PI * sphase + 0.6f);
            ax = 0.35f * swing + 0.02f * gauss();
            ay = 0.20f * step + 0.02f * gauss();
            az = 1 + 0.15f * step * swing + 0.02f * gauss();
            float lin = 0.7f * ax / 0.35f + 0.5f * ay / 0.20f;      /* linear leak */
            float nl = swing * fabsf(step);                         /* not linear in accel */
            art = w->artifact * amp * ((1 - w->nonlinear) * lin + w->nonlinear * 1.5f * nl) / 1.2f;
            cad = (int)w->cadence;
        }
        float ir = dc - amp * beat + 0.5f * amp * sinf(2 * HR_PI * 0.25f * t) + art + 40 * gauss();
        hr_push(&h, (uint32_t)ir, ax, ay, az, t > 25 ? cad : 0, walking);

        if (i % HR_FS == 0 && t >= 25 && t < 80) {            /* score the walk */
            scored++;
            shown += h.bpm > 0;
            ok += h.bpm > 0 && fabsf(h.bpm - hr) <= 8;
        }
    }
    static const char *M[] = { "paused (old)", "no handling", "NEW" };
    printf("  %-13s reading shown %3d%%   within 8 BPM of truth %3d%%\n",
           M[mode], 100 * shown / scored, 100 * ok / scored);
}

int main(void)
{
    const walk_t walks[] = {
        { "walk 112 steps/min, motion 3x pulse, mostly linear", 112, 3, 0.2f },
        { "walk 112 steps/min, motion 3x pulse, half nonlinear", 112, 3, 0.5f },
        { "brisk walk 125 steps/min, motion 5x pulse", 125, 5, 0.3f },
    };
    for (size_t i = 0; i < sizeof(walks) / sizeof(walks[0]); i++) {
        printf("%s\n", walks[i].name);
        for (int m = 0; m < 3; m++) run(&walks[i], m);
    }
    return 0;
}
