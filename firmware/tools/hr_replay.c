/*
 * Replay a raw IR recording (from the "raw" firmware build) through the new
 * heart-rate algorithm and the previous peak-picking one, side by side.
 *
 *   cc -O2 -o /tmp/hr_replay tools/hr_replay.c -lm
 *   /tmp/hr_replay recording.txt
 *
 * Input lines: "r:<ir>,<moving>,<led>" at 100 Hz; other lines are ignored.
 */
#include <stdio.h>
#include <string.h>

#define main hr_sim_main      /* reuse the old detector from hr_sim.c */
#include "hr_sim.c"
#undef main

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "usage: %s recording.txt\n", argv[0]);
        return 1;
    }
    FILE *f = fopen(argv[1], "r");
    if (!f) {
        perror(argv[1]);
        return 1;
    }
    static hr_t h, g;                        /* h = new, g = previous "pause while moving" */
    old_t o = { 0 };
    hr_init(&h);
    hr_init(&g);
    g.use_anc = g.use_cadence = false;
    g.gate_motion = true;

    char line[160];
    unsigned long ir;
    int moving, led, cad, last_led = -1;
    float ax, ay, az;
    long n = 0;
    double ir_sum = 0;
    printf("  time   IR(avg)  LED  cad   new BPM  q  moving | paused BPM | first BPM\n");
    while (fgets(line, sizeof(line), f)) {
        int got = sscanf(line, "r:%lu,%d,%d,%f,%f,%f,%d", &ir, &moving, &led, &ax, &ay, &az, &cad);
        if (got < 3) {
            continue;
        }
        if (got < 7) {                       /* older recordings: no accelerometer */
            ax = ay = 0;
            az = 1;
            cad = 0;
        }
        if (last_led >= 0 && led != last_led) {
            hr_settle(&h);    /* what the firmware does after an auto-gain step */
            hr_settle(&g);
        }
        last_led = led;
        hr_push(&h, (uint32_t)ir, ax, ay, az, cad, moving);
        hr_push(&g, (uint32_t)ir, ax, ay, az, cad, moving);
        old_push(&o, (uint32_t)ir);
        ir_sum += ir;
        if (++n % HR_FS == 0) {
            printf("%5lds  %7.0f  0x%02X  %3d   %6.1f %3d   %s   |  %6.1f    |  %6.1f\n", n / HR_FS,
                   ir_sum / HR_FS, led, cad, h.bpm, h.quality, h.motion ? "yes" : " - ", g.bpm, o.bpm);
            ir_sum = 0;
        }
    }
    fclose(f);
    return 0;
}
