/*
 * Desktop test for src/activity.c: synthetic wrist accelerometer signals.
 *
 *   cc -O2 -o /tmp/act_sim tools/act_sim.c -lm && /tmp/act_sim
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#include "../src/activity.c"

static float gauss(void)
{
    float u = (rand() + 1.0f) / 2147483648.0f, v = (rand() + 1.0f) / 2147483648.0f;
    return sqrtf(-2 * logf(u)) * cosf(6.2831853f * v);
}

static const char *NAMES[] = { "still", "moving", "walking", "running" };

/* steps_per_min = 0 for no stepping; bumps = isolated gestures per minute. */
static void run(const char *name, float secs, float spm, float impact_g, float swing_g,
                float noise_g, float bumps_per_min)
{
    static act_t a;
    act_init(&a);
    srand(7);
    float phase = 0, gx = 0;
    int true_steps = 0, bump_left = 0;
    for (int i = 0; i < (int)(secs * ACT_FS); i++) {
        float t = (float)i / ACT_FS;
        float mag = 1.0f + noise_g * gauss();
        if (spm > 0 && t > 2) {
            float prev = phase;
            phase += spm / 60.0f / ACT_FS * (1 + 0.03f * gauss());
            if (floorf(phase) != floorf(prev)) true_steps++;
            float p = phase - floorf(phase);
            mag += impact_g * expf(-powf((p - 0.1f) / 0.05f, 2))    /* heel strike */
                 - 0.3f * impact_g * expf(-powf((p - 0.5f) / 0.15f, 2))
                 + swing_g * sinf(3.14159265f * phase);              /* arm swing, half rate */
            gx = 40 + 20 * sinf(3.14159265f * phase);
        } else if (bumps_per_min > 0) {
            if (bump_left > 0) {
                mag += 0.4f * sinf(3.14159265f * (30 - bump_left) / 30.0f);
                bump_left--;
            } else if ((float)rand() / RAND_MAX < bumps_per_min / 60.0f / ACT_FS) {
                bump_left = 30;
            }
            gx = bump_left ? 60 : 2;
        } else {
            gx = 0.5f;
        }
        act_push(&a, 0, 0, mag, fabsf(gx));
    }
    printf("%-36s true steps %4d  counted %4d  cadence %3d  activity %s\n",
           name, true_steps, a.steps, a.cadence, NAMES[a.activity]);
}

int main(void)
{
    run("sitting still (60 s)", 60, 0, 0, 0, 0.004f, 0);
    run("typing / small fidgets (60 s)", 60, 0, 0, 0, 0.03f, 0);
    run("isolated arm gestures, 12/min (60 s)", 60, 0, 0, 0, 0.01f, 12);
    run("walking 105 spm (60 s)", 60, 105, 0.35f, 0.12f, 0.03f, 0);
    run("slow walk 85 spm, weak (60 s)", 60, 85, 0.18f, 0.08f, 0.03f, 0);
    run("brisk walk 125 spm (60 s)", 60, 125, 0.45f, 0.15f, 0.03f, 0);
    run("running 165 spm (60 s)", 60, 165, 1.0f, 0.3f, 0.05f, 0);
    return 0;
}
