/* Host unit test for qnx/common/clocksync.c. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#include "../qnx/common/clocksync.h"

static int failures;

#define CHECK(cond, ...) do { \
    if (!(cond)) { failures++; printf("  FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } \
} while (0)

static uint32_t rng_state = 12345;
static double uniform(void)
{
    rng_state = rng_state * 1664525u + 1013904223u;
    return ((rng_state >> 8) + 1) / 16777217.0;
}

/* Source clock runs at (1 - skew) of local time; delay = 0.1 ms + exponential jitter. */
static double run_case(double skew, double jitter_ms, double seconds, double *worst_ms)
{
    clocksync_t cs;
    clocksync_init(&cs, 500000000LL);
    const int64_t base = 777000000000LL;       /* true offset at local time 0 */
    double worst = 0.0, sum = 0.0;
    int n = 0;

    for (double t = 0.0; t < seconds; t += 0.010) {
        int64_t t_local_emit = (int64_t)(t * 1e9) + 5000000000LL;
        int64_t t_src = t_local_emit - base - (int64_t)(skew * t * 1e9);
        double delay_ms = 0.1 - jitter_ms * log(uniform());
        int64_t t_rx = t_local_emit + (int64_t)(delay_ms * 1e6);
        int64_t est = clocksync_update(&cs, t_rx, t_src);
        /* the true age of this sample is delay_ms; the estimator sees t_rx - (t_src + est) */
        double age_ms = (double)(t_rx - (t_src + est)) / 1e6;
        double err = age_ms - delay_ms;
        if (t > 4.0) {
            if (fabs(err) > worst) worst = fabs(err);
            sum += err;
            n++;
        }
    }
    *worst_ms = worst;
    return n ? sum / n : 0.0;
}

int main(void)
{
    double worst, mean;

    printf("test_clocksync\n");
    mean = run_case(0.0, 1.0, 20.0, &worst);
    printf("  skew 0     : mean err %+.3f ms, worst %.3f ms\n", mean, worst);
    CHECK(worst < 0.5, "no skew: worst %.3f", worst);

    mean = run_case(0.02, 1.0, 20.0, &worst);
    printf("  skew +2 %%  : mean err %+.3f ms, worst %.3f ms\n", mean, worst);
    CHECK(worst < 0.8, "2%% slow source: worst %.3f", worst);
    CHECK(fabs(mean) < 0.4, "2%% slow source: mean %.3f", mean);

    mean = run_case(-0.01, 2.0, 20.0, &worst);
    printf("  skew -1 %%  : mean err %+.3f ms, worst %.3f ms\n", mean, worst);
    CHECK(worst < 1.2, "1%% fast source: worst %.3f", worst);

    /* a source restart (boot time jumps back) must be followed, not averaged */
    clocksync_t cs;
    clocksync_init(&cs, 500000000LL);
    int64_t est = 0;
    for (int i = 0; i < 300; i++)
        est = clocksync_update(&cs, 1000000000LL + i * 10000000LL, 50000000000LL + i * 10000000LL);
    CHECK(llabs(est - (1000000000LL - 50000000000LL)) < 100000, "before restart");
    for (int i = 300; i < 600; i++)
        est = clocksync_update(&cs, 1000000000LL + i * 10000000LL, (i - 300) * 10000000LL);
    CHECK(llabs(est - (1000000000LL + 300 * 10000000LL)) < 100000, "after restart: %lld", (long long)est);
    CHECK(cs.resets == 1, "resets %u", cs.resets);

    printf(failures ? "test_clocksync: %d FAILED\n" : "test_clocksync: all passed\n", failures);
    return failures ? 1 : 0;
}
