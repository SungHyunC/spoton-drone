/*
 * test_core.c - host unit tests for the executor core: failsafes of docs/SPEC.md
 * section 8 and the safety invariant "no valve open on stale telemetry".
 *
 * Build and run with the host compiler: make -C tests
 */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "../qnx/spraysched/core.h"

static int g_fail, g_checks;

#define CHECK(cond)                                                              \
    do {                                                                         \
        g_checks++;                                                              \
        if (!(cond)) {                                                           \
            g_fail++;                                                            \
            printf("  FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);             \
        }                                                                        \
    } while (0)

#define MS 1000000LL
#define SPEED 5.0

static core_cfg_t default_cfg(void)
{
    core_cfg_t c;

    memset(&c, 0, sizeof(c));
    c.plan.n_nozzles = 4;
    c.plan.max_windows_per_nozzle = 64;
    c.plan.mode[0] = PLAN_MODE_FULL;
    c.plan.mode[1] = PLAN_MODE_DISTANCE;
    c.plan.mode[2] = PLAN_MODE_TIME;
    c.plan.spacing_m = 0.5;
    c.plan.band_m = 0.5;
    c.plan.tick_s = 0.001;
    c.plan.lag_open_s = 0.060;
    c.plan.lag_close_s = 0.040;
    c.plan.drift_tau_s = 0.12;
    c.plan.margin_m = 0.05;
    c.plan.gap_merge_m = 0.10;
    c.plan.v_nom_mps = 5.0;
    c.plan.v_min_mps = 0.5;
    c.plan.min_on_s = 0.04;
    c.plan.min_off_s = 0.04;
    c.plan.heading_tol_deg = 15.0;
    c.plan.heading_drop_s = 2.0;
    c.plan.extrap_max_s = 0.10;
    c.plan.conf_min = 0.5;
    c.tel_timeout_s = 0.100;
    c.hb_timeout_s = 0.200;
    c.frames_stall_s = 1.0;
    c.tel_fresh_needed = 3;
    c.v_max_mps = 8.0;
    c.visible_ahead_m = 5.1;
    c.fallback = FALLBACK_STOP;
    return c;
}

/* Simulation: flies north at SPEED; telemetry at 100 Hz and heartbeats at 10 Hz
 * arrive unless switched off. */
typedef struct {
    core_t     core;
    core_tel_t tel;
    int        tick;        /* ms since start */
    int        tel_on, hb_on;
    int        stopped;     /* telemetry reports zero speed */
    uint32_t   frames;
    uint32_t   mask[PLAN_BANKS];
    int        last_cause[PLAN_BANKS]; /* cause of the last edge per bank */
    int        n_set[PLAN_BANKS], n_clr[PLAN_BANKS];
} sim_t;

static void sim_init(sim_t *s, const core_cfg_t *cfg)
{
    memset(s, 0, sizeof(*s));
    core_init(&s->core, cfg);
    s->tel_on = s->hb_on = 1;
}

static void sim_run(sim_t *s, int ms)
{
    plan_out_t out[PLAN_BANKS];
    int i, b;

    for (i = 0; i < ms; i++) {
        const int64_t now = (int64_t)(++s->tick) * MS;

        if (s->tel_on && s->tick % 10 == 0) {
            s->tel.valid = 1;
            s->tel.seq++;
            s->tel.t_rx_ns = now;
            s->tel.state.n_m = SPEED * s->tick / 1000.0;
            s->tel.state.vn_mps = s->stopped ? 0.0 : SPEED;
            s->tel.state.t_sample_ns = now;
        }
        if (s->hb_on && s->tick % 100 == 0) {
            s->frames += 3;
            core_on_heartbeat(&s->core, now, s->frames, 1);
        }
        core_tick(&s->core, &s->tel, now, out);
        for (b = 0; b < PLAN_BANKS; b++) {
            if (out[b].set_mask || out[b].clr_mask) s->last_cause[b] = out[b].cause;
            if (out[b].set_mask) s->n_set[b]++;
            if (out[b].clr_mask) s->n_clr[b]++;
            s->mask[b] = (s->mask[b] | out[b].set_mask) & ~out[b].clr_mask;
            CHECK(s->mask[b] == out[b].mask);
            CHECK(s->mask[b] == s->core.plan.on_mask[b]);
        }
    }
}

static int sim_add_weed(sim_t *s, double ahead_m, double e, double r)
{
    spot_det_t d;

    memset(&d, 0, sizeof(d));
    d.n_m = (float)(SPEED * s->tick / 1000.0 + ahead_m);
    d.e_m = (float)e;
    d.radius_m = (float)r;
    d.conf = 0.9f;
    d.cls = SPOT_CLS_WEED;
    return core_add_detection(&s->core, &d, &s->tel, (int64_t)s->tick * MS);
}

/* 1. Nothing sprays outside a run; a run sprays planned windows. */
static void test_run_gating(void)
{
    core_cfg_t cfg = default_cfg();
    static sim_t s;

    sim_init(&s, &cfg);
    sim_run(&s, 300);
    CHECK(sim_add_weed(&s, 3.0, 0.30, 0.05) == 0); /* no run: ignored */
    sim_run(&s, 1500);
    CHECK(s.n_set[0] == 0);

    core_start_run(&s.core, 7);
    sim_run(&s, 50);
    CHECK(s.core.failsafe == FAILSAFE_NONE);
    CHECK(sim_add_weed(&s, 3.0, 0.30, 0.05) == 1);
    sim_run(&s, 1500);
    CHECK(s.n_set[0] == 1 && s.n_clr[0] == 1);
    CHECK(s.n_set[1] == 1 && s.n_set[2] == 1); /* shadow banks run the same windows */
    CHECK(s.last_cause[0] == CAUSE_PLAN);

    /* STOP_RUN closes an open valve with cause STOP */
    sim_add_weed(&s, 3.0, 0.30, 0.50); /* long window */
    sim_run(&s, 480);
    CHECK(s.mask[0] != 0);
    core_stop_run(&s.core);
    sim_run(&s, 1);
    CHECK(s.mask[0] == 0 && s.last_cause[0] == CAUSE_STOP);
}

/* 2. Telemetry loss closes everything within tel_timeout + 1 tick. */
static void test_tel_stale(void)
{
    core_cfg_t cfg = default_cfg();
    static sim_t s;
    int t_lost, waited = 0;

    sim_init(&s, &cfg);
    core_start_run(&s.core, 1);
    sim_run(&s, 50);
    sim_add_weed(&s, 3.0, 0.0, 1.50); /* a 3 m long window on nozzles 1 and 2 */
    sim_run(&s, 400);
    CHECK(s.mask[0] != 0);

    s.tel_on = 0;
    t_lost = (s.tick / 10) * 10; /* arrival time of the last sample */
    while (s.mask[0] != 0 && waited < 500) {
        sim_run(&s, 1);
        waited++;
    }
    CHECK(s.mask[0] == 0 && s.mask[1] == 0 && s.mask[2] == 0);
    CHECK(s.tick - t_lost <= 100 + 1);
    CHECK(s.last_cause[0] == CAUSE_TEL_STALE);
    CHECK(s.core.failsafe == FAILSAFE_TEL_STALE);
    sim_run(&s, 300);
    CHECK(s.mask[0] == 0);
    CHECK(s.core.invariant_trips == 0);

    /* recovery needs three fresh samples: 10, 20, 30 ms after telemetry returns */
    s.tel_on = 1;
    s.tick = (s.tick / 10) * 10; /* align so the next sample is 10 ms away */
    sim_run(&s, 25);
    CHECK(s.core.failsafe == FAILSAFE_TEL_STALE && s.mask[0] == 0);
    sim_run(&s, 10);
    CHECK(s.core.failsafe == FAILSAFE_NONE);
    CHECK(s.core.invariant_trips == 0);
}

/* 3. Detector silent, fallback "stop": existing windows finish, nothing else opens. */
static void test_det_stale_stop(void)
{
    core_cfg_t cfg = default_cfg();
    static sim_t s;

    sim_init(&s, &cfg);
    core_start_run(&s.core, 1);
    sim_run(&s, 150);
    CHECK(s.core.failsafe == FAILSAFE_NONE);
    sim_add_weed(&s, 3.0, 0.30, 0.05);
    s.hb_on = 0;
    sim_run(&s, 250);
    CHECK(s.core.failsafe == FAILSAFE_DET_STALE);
    sim_run(&s, 1200);
    CHECK(s.n_set[0] == 1 && s.n_clr[0] == 1); /* the planned window was still sprayed */
    CHECK(s.last_cause[0] == CAUSE_PLAN);
    s.hb_on = 1;
    sim_run(&s, 150);
    CHECK(s.core.failsafe == FAILSAFE_NONE);
}

/* 4. Detector silent, fallback "blanket": everything opens until the detector is back. */
static void test_det_stale_blanket(void)
{
    core_cfg_t cfg = default_cfg();
    static sim_t s;

    cfg.fallback = FALLBACK_BLANKET;
    sim_init(&s, &cfg);
    core_start_run(&s.core, 1);
    sim_run(&s, 150);
    CHECK(s.mask[0] == 0);
    s.hb_on = 0;
    sim_run(&s, 300);
    CHECK(s.mask[0] == 0xFu && s.mask[1] == 0xFu && s.mask[2] == 0xFu);
    CHECK(s.last_cause[0] == CAUSE_BLANKET);
    CHECK(s.core.failsafe == FAILSAFE_DET_STALE);

    /* telemetry loss still wins over blanket */
    s.tel_on = 0;
    sim_run(&s, 120);
    CHECK(s.mask[0] == 0 && s.last_cause[0] == CAUSE_TEL_STALE);
    s.tel_on = 1;
    sim_run(&s, 60);
    CHECK(s.mask[0] == 0xFu);

    s.hb_on = 1;
    sim_run(&s, 120);
    CHECK(s.mask[0] == 0 && s.last_cause[0] == CAUSE_BLANKET);
    CHECK(s.core.failsafe == FAILSAFE_NONE);

    /* switching the fallback at run time */
    core_set_fallback(&s.core, FALLBACK_STOP);
    s.hb_on = 0;
    sim_run(&s, 400);
    CHECK(s.mask[0] == 0);
    CHECK(s.core.invariant_trips == 0);
}

/* 5. A heartbeat that keeps coming with a frozen frame counter is a detector failure. */
static void test_frames_stall(void)
{
    core_cfg_t cfg = default_cfg();
    static sim_t s;
    int i;

    sim_init(&s, &cfg);
    core_start_run(&s.core, 1);
    sim_run(&s, 150);
    CHECK(s.core.failsafe == FAILSAFE_NONE);
    s.hb_on = 0;
    for (i = 0; i < 15; i++) {
        sim_run(&s, 100);
        core_on_heartbeat(&s.core, (int64_t)s.tick * MS, s.frames, 1); /* same frame count */
    }
    CHECK(s.core.failsafe == FAILSAFE_DET_STALE);
}

/* 6. Status reflects the state; advisories fire on overspeed. */
static void test_status(void)
{
    core_cfg_t cfg = default_cfg();
    static sim_t s;
    spot_status_t st;

    cfg.v_max_mps = 4.0;
    sim_init(&s, &cfg);
    core_start_run(&s.core, 1);
    sim_run(&s, 150);
    memset(&st, 0, sizeof(st));
    core_fill_status(&s.core, &st);
    CHECK(st.ticks == 150);
    CHECK(fabs(st.v_mps - SPEED) < 1e-6);
    CHECK(st.advisory & ADVISORY_OVERSPEED);
    CHECK(!(st.advisory & ADVISORY_LOOKAHEAD_SHORT));
    CHECK(st.tel_age_ms <= 10.0f);
    CHECK(st.failsafe == FAILSAFE_NONE && st.fallback == FALLBACK_STOP);
    core_set_boom_down(&s.core, 1);
    sim_run(&s, 1);
    CHECK(s.core.failsafe == FAILSAFE_BOOM_DOWN);
    CHECK(core_sizeof() == sizeof(core_t));
}

/* 4b. fallback "blanket" with the field bounds: sprays only between the two north coordinates.
 * The simulated vehicle is at n = 5 m/s * t, so [1.0, 2.5] m is t = 0.2 .. 0.5 s. */
static void test_blanket_bounds(void)
{
    core_cfg_t cfg = default_cfg();
    static sim_t s;

    cfg.fallback = FALLBACK_BLANKET;
    cfg.blanket_bounded = 1;
    cfg.blanket_n_min_m = 1.0;
    cfg.blanket_n_max_m = 2.5;
    sim_init(&s, &cfg);
    core_start_run(&s.core, 1);
    sim_run(&s, 150);
    s.hb_on = 0;
    sim_run(&s, 250); /* t = 0.40 s, n = 2.0 m: the detector has been silent for 0.25 s */
    CHECK(s.mask[0] == 0xFu);
    sim_run(&s, 300); /* t = 0.70 s, n = 3.5 m: past the end of the field */
    CHECK(s.mask[0] == 0 && s.last_cause[0] == CAUSE_BLANKET);
    CHECK(s.core.failsafe == FAILSAFE_DET_STALE);
}

/* 4c. blanket, then too slow, then the detector is back: the closes were for "slow", and no
 * later close is labelled as the end of the blanket. */
static void test_blanket_slow_then_back(void)
{
    core_cfg_t cfg = default_cfg();
    static sim_t s;

    cfg.fallback = FALLBACK_BLANKET;
    sim_init(&s, &cfg);
    core_start_run(&s.core, 1);
    sim_run(&s, 150);
    s.hb_on = 0;
    sim_run(&s, 300);
    CHECK(s.mask[0] == 0xFu);
    s.stopped = 1;
    sim_run(&s, 50);
    CHECK(s.mask[0] == 0 && s.last_cause[0] == CAUSE_SLOW);
    s.hb_on = 1;
    sim_run(&s, 120);
    s.stopped = 0;
    sim_run(&s, 50);
    CHECK(s.core.failsafe == FAILSAFE_NONE && s.last_cause[0] == CAUSE_SLOW);
    CHECK(sim_add_weed(&s, 3.0, 0.30, 0.05) == 1);
    sim_run(&s, 1500);
    CHECK(s.mask[0] == 0 && s.last_cause[0] == CAUSE_PLAN);
}

int main(void)
{
    static const struct {
        const char *name;
        void (*fn)(void);
    } tests[] = {
        {"run gating and STOP_RUN", test_run_gating},
        {"telemetry stale", test_tel_stale},
        {"detector stale, fallback stop", test_det_stale_stop},
        {"detector stale, fallback blanket", test_det_stale_blanket},
        {"fallback blanket inside the field bounds", test_blanket_bounds},
        {"fallback blanket, too slow, detector back", test_blanket_slow_then_back},
        {"frame counter stall", test_frames_stall},
        {"status and advisories", test_status},
    };
    size_t i;

    for (i = 0; i < sizeof(tests) / sizeof(tests[0]); i++) {
        int before = g_fail;

        tests[i].fn();
        printf("%s  core test %s\n", g_fail == before ? "ok  " : "FAIL", tests[i].name);
    }
    printf("%d checks, %d failed\n", g_checks, g_fail);
    return g_fail ? 1 : 0;
}
