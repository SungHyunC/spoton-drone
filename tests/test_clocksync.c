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

#define BASE_NS      777000000000LL  /* true offset at local time 0 */
#define T0_NS        5000000000LL    /* local time at which a scenario starts */
#define MIN_DELAY_MS 0.1             /* the fastest a message ever arrives */
#define STEP_MS      4.0             /* how much older an aged sample is (one PX4 simulation step) */

typedef struct {
    double skew;         /* the source runs at (1 - skew) of local time */
    double jitter_ms;    /* mean of the exponential part of the transport delay */
    double seconds;
    double late_s;       /* position samples are aged for late_s seconds, ... */
    double fresh_s;      /* ... then fresh for fresh_s seconds, and so on (late_s 0: never aged) */
    double sent_hz;      /* messages stamped as they are sent (TIMESYNC), 0 = none */
    double sent_from_s, sent_to_s;   /* when those are flowing */
    double slow_from_s, slow_to_s;   /* the link adds slow_ms to every message in between */
    double slow_ms;
    double from_s;       /* errors are judged from this time on */
} scenario_t;

typedef struct {
    double worst_ms, mean_ms, skew_est;
    int    fit_points, synced;
    uint32_t resets;
} result_t;

static int64_t last_rx_ns;

/* One observation: a message stamped age_ms before it left at local time t_s.
 * Returns the error of the estimate at its arrival, in ms. */
static double observe(clocksync_t *cs, const scenario_t *sc, double t_s, double age_ms, int kind)
{
    double stamp_s = t_s - age_ms / 1e3;
    int64_t t_src = (int64_t)(stamp_s * 1e9) + T0_NS - BASE_NS - (int64_t)(sc->skew * stamp_s * 1e9);
    double delay_ms = MIN_DELAY_MS - sc->jitter_ms * log(uniform());
    int64_t t_rx, est;
    double truth;

    if (t_s >= sc->slow_from_s && t_s < sc->slow_to_s) delay_ms += sc->slow_ms;
    t_rx = (int64_t)(t_s * 1e9) + T0_NS + (int64_t)(delay_ms * 1e6);
    if (t_rx < last_rx_ns) t_rx = last_rx_ns; /* a receiver reads its clock in order */
    last_rx_ns = t_rx;
    est = clocksync_observe(cs, t_rx, t_src, kind);
    /* the offset at the time of arrival, as the fastest message would show it */
    truth = (double)BASE_NS + sc->skew * (double)(t_rx - T0_NS) + MIN_DELAY_MS * 1e6;
    return ((double)est - truth) / 1e6;
}

static result_t run(const scenario_t *sc)
{
    clocksync_t cs;
    result_t r = { 0.0, 0.0, 0.0, 0, 0, 0 };
    double next_sent = sc->sent_from_s, sum = 0.0, err;
    int n = 0;

    last_rx_ns = 0;
    clocksync_init(&cs, 0);
    for (double t = 0.0; t < sc->seconds; t += 0.010) {
        double cycle = sc->late_s + sc->fresh_s;
        int aged = sc->late_s > 0.0 && fmod(t, cycle) < sc->late_s;

        if (sc->sent_hz > 0.0 && t >= next_sent && t < sc->sent_to_s) {
            observe(&cs, sc, t, 0.0, CLOCKSYNC_SENT);
            next_sent += 1.0 / sc->sent_hz;
        }
        err = observe(&cs, sc, t, aged ? STEP_MS : 0.0, CLOCKSYNC_SAMPLE);
        if (t >= sc->from_s) {
            if (fabs(err) > r.worst_ms) r.worst_ms = fabs(err);
            sum += err;
            n++;
        }
    }
    r.mean_ms = n ? sum / n : 0.0;
    r.skew_est = cs.skew;
    r.fit_points = cs.fit_points;
    r.synced = cs.synced;
    r.resets = cs.resets;
    return r;
}

static void show(const char *name, const scenario_t *sc, const result_t *r)
{
    printf("  %-36s mean err %+.3f ms, worst %.3f ms, rate %+.1f ppm (true %+.1f), %d blocks in the fit\n",
           name, r->mean_ms, r->worst_ms, r->skew_est * 1e6, sc->skew * 1e6, r->fit_points);
}

#define ALWAYS 0.0, 1e9
#define NEVER  0.0, 0.0

int main(void)
{
    result_t r;

    printf("test_clocksync\n");

    /* --- messages stamped at send (TIMESYNC, 20 Hz); the position samples are fresh --- */
    scenario_t steady = { 0.0, 0.3, 120.0, 0.0, 0.0, 20.0, ALWAYS, NEVER, 0.0, 10.0 };
    r = run(&steady);
    show("steady clocks", &steady, &r);
    CHECK(r.worst_ms < 0.3, "steady: worst %.3f", r.worst_ms);
    CHECK(fabs(r.skew_est) < 5e-6, "steady: rate %.1f ppm", r.skew_est * 1e6);
    CHECK(r.synced == 1 && r.resets == 0, "steady: synced %d resets %u", r.synced, r.resets);

    scenario_t slow = { 100e-6, 0.3, 180.0, 0.0, 0.0, 20.0, ALWAYS, NEVER, 0.0, 20.0 };
    r = run(&slow);
    show("source 100 ppm slow", &slow, &r);
    CHECK(r.worst_ms < 0.3, "100 ppm: worst %.3f", r.worst_ms);
    CHECK(fabs(r.skew_est - 100e-6) < 5e-6, "100 ppm: rate %.1f ppm", r.skew_est * 1e6);

    scenario_t fast = { -200e-6, 0.3, 180.0, 0.0, 0.0, 20.0, ALWAYS, NEVER, 0.0, 20.0 };
    r = run(&fast);
    show("source 200 ppm fast", &fast, &r);
    CHECK(r.worst_ms < 0.4, "-200 ppm: worst %.3f", r.worst_ms);
    CHECK(fabs(r.skew_est + 200e-6) < 5e-6, "-200 ppm: rate %.1f ppm", r.skew_est * 1e6);

    /* before there is a rate (first 8 s) the error is bounded by the drift over that time */
    scenario_t early = { 100e-6, 0.3, 10.0, 0.0, 0.0, 20.0, ALWAYS, NEVER, 0.0, 1.0 };
    r = run(&early);
    show("first 10 s, 100 ppm", &early, &r);
    CHECK(r.worst_ms < 1.2, "early: worst %.3f", r.worst_ms);

    /* What PX4 does: for 20 s every position sample is one step old when it leaves, then
     * one second of fresh ones. With TIMESYNC the samples' stamps are not observations,
     * so the estimate does not follow them up by 4 ms. */
    scenario_t aged = { 50e-6, 0.3, 240.0, 20.0, 1.0, 20.0, ALWAYS, NEVER, 0.0, 10.0 };
    r = run(&aged);
    show("aged samples, with TIMESYNC", &aged, &r);
    CHECK(r.worst_ms < 0.3, "aged samples with TIMESYNC: worst %.3f", r.worst_ms);
    CHECK(fabs(r.skew_est - 50e-6) < 5e-6, "aged samples with TIMESYNC: rate %.1f ppm", r.skew_est * 1e6);

    /* a burst of other traffic slows every message by 2 ms for 10 s: the floor stays */
    scenario_t burst = { 20e-6, 0.3, 120.0, 0.0, 0.0, 20.0, ALWAYS, 70.0, 80.0, 2.0, 20.0 };
    r = run(&burst);
    show("link 2 ms slower for 10 s", &burst, &r);
    CHECK(r.worst_ms < 0.3, "slow link: worst %.3f", r.worst_ms);

    /* --- no TIMESYNC: the floor under the samples' own stamps, no rate --- */
    scenario_t samples = { 0.0, 0.3, 240.0, 20.0, 1.0, 0.0, NEVER, NEVER, 0.0, 25.0 };
    r = run(&samples);
    show("aged samples in 20 s runs, alone", &samples, &r);
    CHECK(r.worst_ms < 0.3, "samples alone: worst %.3f", r.worst_ms);
    CHECK(r.synced == 0 && r.skew_est == 0.0, "samples alone: synced %d rate %g", r.synced, r.skew_est);

    /* samples that are always aged cannot be told from a clock that is 4 ms ahead */
    scenario_t blind = { 0.0, 0.3, 120.0, 1000.0, 1.0, 0.0, NEVER, NEVER, 0.0, 10.0 };
    r = run(&blind);
    show("always aged samples, alone", &blind, &r);
    CHECK(fabs(r.mean_ms - STEP_MS) < 0.3, "always aged, alone: mean %.3f", r.mean_ms);

    /* --- changes of the source --- */
    /* TIMESYNC stops after 60 s: after CLOCKSYNC_STALE_NS the samples' stamps are used as
     * well, on top of the floor and the rate that TIMESYNC gave */
    scenario_t stops = { 80e-6, 0.3, 100.0, 0.0, 0.0, 20.0, 0.0, 60.0, NEVER, 0.0, 10.0 };
    r = run(&stops);
    show("TIMESYNC stops after 60 s", &stops, &r);
    CHECK(r.worst_ms < 0.3, "TIMESYNC stops: worst %.3f", r.worst_ms);
    CHECK(r.synced == 0 && r.resets == 0, "TIMESYNC stops: synced %d resets %u", r.synced, r.resets);
    CHECK(fabs(r.skew_est - 80e-6) < 5e-6, "TIMESYNC stops: rate %.1f ppm", r.skew_est * 1e6);

    /* and it starts 30 s late, while the samples are aged: the estimate drops to the floor */
    scenario_t starts = { 0.0, 0.3, 120.0, 1000.0, 1.0, 20.0, 30.0, 1e9, NEVER, 0.0, 31.0 };
    r = run(&starts);
    show("TIMESYNC starts after 30 s", &starts, &r);
    CHECK(r.worst_ms < 0.3, "TIMESYNC starts: worst %.3f", r.worst_ms);
    CHECK(r.synced == 1 && r.resets == 1, "TIMESYNC starts: synced %d resets %u", r.synced, r.resets);

    /* a source restart (boot time jumps back) must be followed at once, by either kind */
    for (int kind = CLOCKSYNC_SAMPLE; kind <= CLOCKSYNC_SENT; kind++) {
        clocksync_t cs;
        int64_t est = 0;

        clocksync_init(&cs, 0);
        for (int i = 0; i < 300; i++)
            est = clocksync_observe(&cs, 1000000000LL + i * 10000000LL,
                                    50000000000LL + i * 10000000LL, kind);
        CHECK(llabs(est - (1000000000LL - 50000000000LL)) < 100000, "before restart, kind %d", kind);
        for (int i = 300; i < 600; i++)
            est = clocksync_observe(&cs, 1000000000LL + i * 10000000LL, (i - 300) * 10000000LL, kind);
        CHECK(llabs(est - (1000000000LL + 300 * 10000000LL)) < 100000,
              "after restart, kind %d: %lld", kind, (long long)est);
        CHECK(cs.resets == 1, "kind %d: resets %u", kind, cs.resets);
    }
    {   /* built from TIMESYNC, then the first message of a restarted source is a sample */
        clocksync_t cs;
        int64_t est = 0;

        clocksync_init(&cs, 0);
        for (int i = 0; i < 300; i++)
            est = clocksync_observe(&cs, 1000000000LL + i * 10000000LL,
                                    50000000000LL + i * 10000000LL, CLOCKSYNC_SENT);
        est = clocksync_observe(&cs, 1000000000LL + 300 * 10000000LL, 0, CLOCKSYNC_SAMPLE);
        CHECK(llabs(est - (1000000000LL + 300 * 10000000LL)) < 100000, "restart seen in a sample: %lld",
              (long long)est);
        CHECK(cs.synced == 0 && cs.resets == 1, "restart seen in a sample: synced %d resets %u",
              cs.synced, cs.resets);
    }
    CHECK(clocksync_sizeof() == sizeof(clocksync_t), "sizeof");

    printf(failures ? "test_clocksync: %d FAILED\n" : "test_clocksync: all passed\n", failures);
    return failures ? 1 : 0;
}
