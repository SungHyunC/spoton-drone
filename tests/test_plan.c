/*
 * test_plan.c - host unit tests for the planning core (docs/SPEC.md section 7.6).
 *
 * Build and run with the host compiler: make -C tests
 *
 * The simulated vehicle flies north along e = 0. The "plant" here uses the same
 * valve lag and drift as the planner assumes, so the landing errors measure the
 * trigger logic only.
 */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "../qnx/spraysched/plan.h"

static int g_fail, g_checks;

#define CHECK(cond)                                                              \
    do {                                                                         \
        g_checks++;                                                              \
        if (!(cond)) {                                                           \
            g_fail++;                                                            \
            printf("  FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);             \
        }                                                                        \
    } while (0)

#define CHECK_NEAR(a, b, tol)                                                    \
    do {                                                                         \
        double a_ = (a), b_ = (b);                                               \
        g_checks++;                                                              \
        if (!(fabs(a_ - b_) <= (tol))) {                                         \
            g_fail++;                                                            \
            printf("  FAIL %s:%d: %s = %.6f, expected %.6f +/- %g\n", __FILE__,  \
                   __LINE__, #a, a_, b_, (double)(tol));                         \
        }                                                                        \
    } while (0)

#define MS 1000000LL

static plan_cfg_t default_cfg(void)
{
    plan_cfg_t c;

    memset(&c, 0, sizeof(c));
    c.n_nozzles = 4;
    c.max_windows_per_nozzle = 64;
    c.mode[0] = PLAN_MODE_FULL;
    c.mode[1] = PLAN_MODE_DISTANCE;
    c.mode[2] = PLAN_MODE_TIME;
    c.spacing_m = 0.5;
    c.band_m = 0.5;
    c.x_boom_m = 0.0;
    c.tick_s = 0.001;
    c.lag_open_s = 0.060;
    c.lag_close_s = 0.040;
    c.drift_tau_s = 0.12;
    c.margin_m = 0.05;
    c.gap_merge_m = 0.10;
    c.v_nom_mps = 5.0;
    c.v_min_mps = 0.5;
    c.min_on_s = 0.04;
    c.min_off_s = 0.04;
    c.heading_tol_deg = 15.0;
    c.heading_drop_s = 2.0;
    c.extrap_max_s = 0.10;
    c.conf_min = 0.5;
    return c;
}

/* Speed profile: v1 until t_step, then v2 (north), starting from n0 at t = 0. With
 * t_resume > t_step, v1 again from t_resume (a conveyor belt that stops and restarts). */
typedef struct {
    double v1, v2, t_step, n0, t_resume;
} prof_t;

static double g_lane_e; /* east coordinate of the lane the simulated vehicle flies */

static int resumed(const prof_t *p, double t)
{
    return p->t_resume > p->t_step && t >= p->t_resume;
}

static double prof_vel(const prof_t *p, double t)
{
    if (resumed(p, t)) return p->v1;
    return t < p->t_step ? p->v1 : p->v2;
}

static double prof_pos(const prof_t *p, double t)
{
    if (resumed(p, t))
        return p->n0 + p->v1 * p->t_step + p->v2 * (p->t_resume - p->t_step) +
               p->v1 * (t - p->t_resume);
    return p->n0 + (t < p->t_step ? p->v1 * t : p->v1 * p->t_step + p->v2 * (t - p->t_step));
}

static plan_state_t state_at(const prof_t *p, double t)
{
    plan_state_t s;

    memset(&s, 0, sizeof(s));
    s.n_m = prof_pos(p, t);
    s.e_m = g_lane_e;
    s.vn_mps = prof_vel(p, t);
    s.t_sample_ns = (int64_t)llround(t * 1e9);
    return s;
}

static plan_det_t weed(double n, double e, double r)
{
    plan_det_t d;

    memset(&d, 0, sizeof(d));
    d.n_m = n;
    d.e_m = e;
    d.radius_m = r;
    d.conf = 0.9;
    d.cls = PLAN_CLS_WEED;
    return d;
}

#define MAX_EDGES 16
typedef struct {
    int    n_on, n_off;
    double t_on[MAX_EDGES], t_off[MAX_EDGES];
    float  s_on[MAX_EDGES], s_off[MAX_EDGES]; /* planned positions from the tags */
    int    cause_off[MAX_EDGES];
} edges_t;

/* Run one bank for dur_s at 1 ms ticks, sampling the vehicle every sample_ticks. */
static void run(plan_t *pl, int bank, const prof_t *p, double t0, double dur_s, int sample_ticks,
                int nz, edges_t *e)
{
    const int first = (int)llround(t0 * 1000.0) + 1;
    const int last = (int)llround((t0 + dur_s) * 1000.0);
    int i;

    for (i = first; i <= last; i++) {
        const double t = i / 1000.0;
        const double ts = (double)(i / sample_ticks * sample_ticks) / 1000.0;
        plan_state_t s = state_at(p, ts);
        plan_out_t out;

        plan_step(pl, bank, &s, (int64_t)i * MS, &out);
        if ((out.set_mask >> nz) & 1u) {
            if (e->n_on < MAX_EDGES) {
                e->t_on[e->n_on] = t;
                e->s_on[e->n_on] = out.tag[nz].planned_s_m;
            }
            e->n_on++;
        }
        if ((out.clr_mask >> nz) & 1u) {
            if (e->n_off < MAX_EDGES) {
                e->t_off[e->n_off] = t;
                e->s_off[e->n_off] = out.tag[nz].planned_s_m;
                e->cause_off[e->n_off] = out.cause;
            }
            e->n_off++;
        }
    }
}

/* Where spray lands for a command at t_cmd, with the planner's own lag and drift. */
static double landing(const plan_cfg_t *c, const prof_t *p, double t_cmd, double lag_s)
{
    const double t = t_cmd + lag_s;

    return prof_pos(p, t) + prof_vel(p, t) * c->drift_tau_s;
}

/* 1. A weed at (3.0, +0.30, r 0.05) makes one window [2.90, 3.10] on nozzle 2. */
static void test_window_geometry(void)
{
    plan_cfg_t c = default_cfg();
    prof_t p = {5.0, 5.0, 1e9, 0.0, 0.0};
    plan_state_t s = state_at(&p, 0.0);
    plan_det_t d = weed(3.0, 0.30, 0.05);
    static plan_t pl;
    int bank, nz;

    plan_init(&pl, &c);
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 1);
    for (bank = 0; bank < PLAN_BANKS; bank++) {
        for (nz = 0; nz < 4; nz++) CHECK(pl.noz[bank][nz].n == (nz == 2 ? 1 : 0));
        CHECK_NEAR(pl.noz[bank][2].w[0].s_open, 2.90, 1e-9);
        CHECK_NEAR(pl.noz[bank][2].w[0].s_close, 3.10, 1e-9);
        CHECK(pl.noz[bank][2].w[0].state == PLAN_WIN_PENDING);
    }
    CHECK(plan_windows_active(&pl, 0) == 1);

    /* flying east, the right-hand side is south: R(yaw) maps body +y to -north */
    plan_init(&pl, &c);
    memset(&s, 0, sizeof(s));
    s.ve_mps = 5.0;
    s.yaw_rad = 1.5707963267948966;
    d = weed(-0.30, 3.0, 0.05);
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 1);
    for (nz = 0; nz < 4; nz++) CHECK(pl.noz[0][nz].n == (nz == 2 ? 1 : 0));
    CHECK_NEAR(pl.noz[0][2].w[0].s_open, 2.90, 1e-9);
    CHECK_NEAR(pl.noz[0][2].w[0].u_e, 1.0, 1e-9);
    s = state_at(&p, 0.0);

    /* crops and low-confidence detections are ignored */
    d = weed(4.0, 0.30, 0.05);
    d.cls = 2;
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 0);
    d = weed(4.0, 0.30, 0.05);
    d.conf = 0.2;
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 0);
}

/* 2. A weed on a band boundary makes windows on both neighbouring nozzles. */
static void test_band_boundary(void)
{
    plan_cfg_t c = default_cfg();
    prof_t p = {5.0, 5.0, 1e9, 0.0, 0.0};
    plan_state_t s = state_at(&p, 0.0);
    plan_det_t d = weed(3.0, 0.0, 0.05);
    static plan_t pl;

    plan_init(&pl, &c);
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 2);
    CHECK(pl.noz[0][0].n == 0);
    CHECK(pl.noz[0][1].n == 1);
    CHECK(pl.noz[0][2].n == 1);
    CHECK(pl.noz[0][3].n == 0);

    /* outside every band: nothing */
    d = weed(3.0, 1.30, 0.05);
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 0);

    /* the margin holds across the track too: a weed that ends 3 cm short of the next band
     * opens that band's nozzle as well, one that ends 6 cm short does not */
    plan_init(&pl, &c);
    d = weed(3.0, 0.58, 0.05); /* inside nozzle 3's band, 3 cm from nozzle 2's */
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 2);
    CHECK(pl.noz[0][2].n == 1 && pl.noz[0][3].n == 1);
    plan_init(&pl, &c);
    d = weed(3.0, 0.61, 0.05);
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 1);
    CHECK(pl.noz[0][2].n == 0 && pl.noz[0][3].n == 1);
    plan_init(&pl, &c);
    d = weed(3.0, 1.08, 0.05); /* 3 cm beyond the end of the boom */
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 1);
    CHECK(pl.noz[0][3].n == 1);
}

/* 3. Overlap merge, gap merge, extension while open, and min_off spray-through. */
static void test_merging(void)
{
    plan_cfg_t c = default_cfg();
    prof_t p = {7.0, 7.0, 1e9, 0.0, 0.0};
    plan_state_t s = state_at(&p, 0.0);
    plan_det_t d;
    static plan_t pl;
    edges_t e;

    plan_init(&pl, &c);
    d = weed(5.00, 0.30, 0.05);
    plan_add_detection(&pl, &d, &s, 0);
    d = weed(5.15, 0.30, 0.05); /* overlaps [4.90, 5.10] */
    plan_add_detection(&pl, &d, &s, 0);
    CHECK(pl.noz[0][2].n == 1);
    CHECK_NEAR(pl.noz[0][2].w[0].s_open, 4.90, 1e-9);
    CHECK_NEAR(pl.noz[0][2].w[0].s_close, 5.25, 1e-9);
    d = weed(5.40, 0.30, 0.05); /* [5.30, 5.50]: gap 0.05 < gap_merge 0.10 */
    plan_add_detection(&pl, &d, &s, 0);
    CHECK(pl.noz[0][2].n == 1);
    CHECK_NEAR(pl.noz[0][2].w[0].s_close, 5.50, 1e-9);
    d = weed(5.00, 0.30, 0.05); /* a repeat of the first detection changes nothing */
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 0);

    /* run until the window is open, then extend it */
    memset(&e, 0, sizeof(e));
    run(&pl, 0, &p, 0.0, 0.55, 10, 2, &e);
    CHECK(e.n_on == 1 && e.n_off == 0);
    CHECK(pl.noz[0][2].w[0].state == PLAN_WIN_OPEN);
    s = state_at(&p, 0.55);
    d = weed(5.55, 0.30, 0.05); /* [5.45, 5.65] */
    plan_add_detection(&pl, &d, &s, 550 * MS);
    CHECK(pl.noz[0][2].n == 1);
    CHECK_NEAR(pl.noz[0][2].w[0].s_open, 4.90, 1e-9); /* open edge is not moved */
    CHECK_NEAR(pl.noz[0][2].w[0].s_close, 5.65, 1e-9);
    run(&pl, 0, &p, 0.55, 0.5, 10, 2, &e);
    CHECK(e.n_on == 1 && e.n_off == 1);
    CHECK_NEAR(landing(&c, &p, e.t_off[0], c.lag_close_s), 5.65, 0.005);

    /* two windows 0.20 m apart at 7 m/s would need a 9 ms off time: spray through */
    plan_init(&pl, &c);
    s = state_at(&p, 0.0);
    d = weed(5.00, 0.30, 0.05); /* [4.90, 5.10] */
    plan_add_detection(&pl, &d, &s, 0);
    d = weed(5.40, 0.30, 0.05); /* [5.30, 5.50] */
    c.gap_merge_m = 0.10;
    plan_add_detection(&pl, &d, &s, 0);
    CHECK(pl.noz[0][2].n == 2);
    memset(&e, 0, sizeof(e));
    run(&pl, 0, &p, 0.0, 1.2, 10, 2, &e);
    CHECK(e.n_on == 1 && e.n_off == 1);
    CHECK_NEAR(landing(&c, &p, e.t_on[0], c.lag_open_s), 4.90, 0.005);
    CHECK_NEAR(landing(&c, &p, e.t_off[0], c.lag_close_s), 5.50, 0.005);

    /* windows 2 m apart stay separate */
    plan_init(&pl, &c);
    d = weed(5.00, 0.30, 0.05);
    plan_add_detection(&pl, &d, &s, 0);
    d = weed(7.20, 0.30, 0.05);
    plan_add_detection(&pl, &d, &s, 0);
    memset(&e, 0, sizeof(e));
    run(&pl, 0, &p, 0.0, 1.5, 10, 2, &e);
    CHECK(e.n_on == 2 && e.n_off == 2);
    CHECK(e.t_on[1] - e.t_off[0] >= c.min_off_s);

    /* a weed reported right after a close must wait out min_off before the valve re-opens */
    plan_init(&pl, &c);
    d = weed(5.00, 0.30, 0.05);
    plan_add_detection(&pl, &d, &s, 0);
    memset(&e, 0, sizeof(e));
    run(&pl, 0, &p, 0.0, 0.57, 10, 2, &e);
    CHECK(e.n_on == 1 && e.n_off == 1);
    s = state_at(&p, 0.57);
    d = weed(prof_pos(&p, 0.57) + 7.0 * 0.18 + 0.13, 0.30, 0.05); /* due in about 4 ms */
    CHECK(plan_add_detection(&pl, &d, &s, 570 * MS) == 1);
    run(&pl, 0, &p, 0.57, 0.5, 10, 2, &e);
    CHECK(e.n_on == 2 && e.n_off == 2);
    CHECK(e.t_on[1] - e.t_off[0] >= c.min_off_s - 1e-9);
    CHECK(e.t_on[1] - e.t_off[0] < c.min_off_s + 0.003);
}

/* 4. full mode, 7 m/s, 100 Hz samples: landing error within 0.5 cm. */
static void test_full_const(void)
{
    plan_cfg_t c = default_cfg();
    prof_t p = {7.0, 7.0, 1e9, 0.0, 0.0};
    plan_state_t s = state_at(&p, 0.0);
    plan_det_t d = weed(5.00, 0.30, 0.05);
    static plan_t pl;
    edges_t e;

    plan_init(&pl, &c);
    plan_add_detection(&pl, &d, &s, 0);
    memset(&e, 0, sizeof(e));
    run(&pl, 0, &p, 0.0, 1.2, 10, 2, &e);
    CHECK(e.n_on == 1 && e.n_off == 1);
    CHECK_NEAR(e.s_on[0], 4.90, 1e-5);
    CHECK_NEAR(e.s_off[0], 5.10, 1e-5);
    CHECK_NEAR(landing(&c, &p, e.t_on[0], c.lag_open_s), 4.90, 0.005);
    CHECK_NEAR(landing(&c, &p, e.t_off[0], c.lag_close_s), 5.10, 0.005);
    CHECK(pl.noz[0][2].w[0].state == PLAN_WIN_DONE);
    CHECK(plan_windows_active(&pl, 0) == 0);
}

/* 5. distance mode at 3 m/s with fresh samples: sprays (5 - 3) * 0.18 = 36 cm early. */
static void test_distance_off_nominal(void)
{
    plan_cfg_t c = default_cfg();
    prof_t p = {3.0, 3.0, 1e9, 0.0, 0.0};
    plan_state_t s = state_at(&p, 0.0);
    plan_det_t d = weed(5.00, 0.30, 0.05);
    static plan_t pl;
    edges_t e;

    plan_init(&pl, &c);
    plan_add_detection(&pl, &d, &s, 0);
    memset(&e, 0, sizeof(e));
    run(&pl, 1, &p, 0.0, 2.5, 1, 2, &e);
    CHECK(e.n_on == 1 && e.n_off == 1);
    CHECK_NEAR(landing(&c, &p, e.t_on[0], c.lag_open_s) - 4.90, -0.36, 0.01);

    /* at the nominal speed the same mode is accurate */
    p.v1 = p.v2 = 5.0;
    s = state_at(&p, 0.0);
    plan_init(&pl, &c);
    plan_add_detection(&pl, &d, &s, 0);
    memset(&e, 0, sizeof(e));
    run(&pl, 1, &p, 0.0, 1.5, 1, 2, &e);
    CHECK(e.n_on == 1);
    CHECK_NEAR(landing(&c, &p, e.t_on[0], c.lag_open_s), 4.90, 0.01);
}

/* 6. time mode with a 7 -> 3 m/s step after detection is off by more than 10 cm. */
static void test_time_speed_step(void)
{
    plan_cfg_t c = default_cfg();
    prof_t p = {7.0, 3.0, 0.2, 0.0, 0.0};
    plan_state_t s = state_at(&p, 0.0);
    plan_det_t d = weed(5.00, 0.30, 0.05);
    static plan_t pl;
    edges_t e;

    plan_init(&pl, &c);
    plan_add_detection(&pl, &d, &s, 0);
    memset(&e, 0, sizeof(e));
    run(&pl, 2, &p, 0.0, 2.5, 10, 2, &e);
    CHECK(e.n_on == 1 && e.n_off == 1);
    CHECK(fabs(landing(&c, &p, e.t_on[0], c.lag_open_s) - 4.90) > 0.10);

    /* the baseline must not be broken at constant speed ... */
    p.v2 = 7.0;
    plan_init(&pl, &c);
    plan_add_detection(&pl, &d, &s, 0);
    memset(&e, 0, sizeof(e));
    run(&pl, 2, &p, 0.0, 1.2, 10, 2, &e);
    CHECK(e.n_on == 1);
    CHECK_NEAR(landing(&c, &p, e.t_on[0], c.lag_open_s), 4.90, 0.01);

    /* ... and full mode keeps hitting through the same step */
    p.v2 = 3.0;
    plan_init(&pl, &c);
    plan_add_detection(&pl, &d, &s, 0);
    memset(&e, 0, sizeof(e));
    run(&pl, 0, &p, 0.0, 2.5, 10, 2, &e);
    CHECK(e.n_on == 1 && e.n_off == 1);
    CHECK_NEAR(landing(&c, &p, e.t_on[0], c.lag_open_s), 4.90, 0.01);
    CHECK_NEAR(landing(&c, &p, e.t_off[0], c.lag_close_s), 5.10, 0.01);
}

/* 7. A stale snapshot is not extrapolated without bound; force_off closes everything. */
static void test_stale_and_force_off(void)
{
    plan_cfg_t c = default_cfg();
    prof_t p = {5.0, 5.0, 1e9, 0.0, 0.0};
    plan_state_t s = state_at(&p, 0.0);
    plan_det_t d = weed(3.00, 0.30, 0.05);
    static plan_t pl;
    plan_out_t out;
    edges_t e;
    int i, opened = 0;

    /* frozen sample: prediction may advance by extrap_max only, so nothing opens */
    plan_init(&pl, &c);
    plan_add_detection(&pl, &d, &s, 0);
    for (i = 1; i <= 3000; i++) {
        plan_step(&pl, 0, &s, (int64_t)i * MS, &out);
        if (out.mask) opened = 1;
    }
    CHECK(!opened);

    /* open two nozzles, then force them off */
    plan_init(&pl, &c);
    d = weed(3.00, 0.0, 0.20); /* wide weed: nozzles 1 and 2, window [2.75, 3.25] */
    plan_add_detection(&pl, &d, &s, 0);
    memset(&e, 0, sizeof(e));
    run(&pl, 0, &p, 0.0, 0.42, 10, 2, &e);
    CHECK(pl.on_mask[0] == 0x6u);
    plan_force_off(&pl, 0, 1 /* TEL_STALE */, &out);
    CHECK(out.clr_mask == 0x6u && out.mask == 0 && out.set_mask == 0);
    CHECK(out.cause == 1);
    CHECK(pl.on_mask[0] == 0);
    CHECK(pl.noz[0][2].w[0].state == PLAN_WIN_PENDING);
    plan_force_off(&pl, 0, 1, &out); /* idempotent */
    CHECK(out.clr_mask == 0);

    /* telemetry comes back while the window is still in range: it re-opens */
    memset(&e, 0, sizeof(e));
    run(&pl, 0, &p, 0.42, 0.5, 10, 2, &e);
    CHECK(e.n_on == 1 && e.n_off == 1);
    CHECK_NEAR(landing(&c, &p, e.t_off[0], c.lag_close_s), 3.25, 0.005);

    /* blanket opens everything; the next planned step closes what no window needs */
    plan_blanket(&pl, 0, &out);
    CHECK(out.set_mask == 0xFu && out.mask == 0xFu && out.cause == PLAN_CAUSE_BLANKET);
    s = state_at(&p, 2.0);
    plan_step(&pl, 0, &s, 2000 * MS, &out);
    CHECK(out.clr_mask == 0xFu && out.mask == 0);
}

/* 8. A window planned for another heading is not executed and is dropped after 2 s. */
static void test_heading_change(void)
{
    plan_cfg_t c = default_cfg();
    prof_t p = {5.0, 5.0, 1e9, 0.0, 0.0};
    plan_state_t s = state_at(&p, 0.0);
    plan_det_t d = weed(3.00, 0.30, 0.05);
    static plan_t pl;
    plan_out_t out;
    int i, opened = 0;

    plan_init(&pl, &c);
    plan_add_detection(&pl, &d, &s, 0);

    /* now fly east, right over the weed */
    memset(&s, 0, sizeof(s));
    s.ve_mps = 5.0;
    s.yaw_rad = 1.5707963267948966;
    for (i = 1; i <= 1500; i++) {
        s.n_m = 3.25; /* nozzle 2 is 0.25 m south of the vehicle: s = 3.00, inside the window */
        s.e_m = -2.0 + 5.0 * i / 1000.0;
        s.t_sample_ns = (int64_t)i * MS;
        plan_step(&pl, 0, &s, (int64_t)i * MS, &out);
        if (out.mask) opened = 1;
    }
    CHECK(!opened);
    CHECK(pl.noz[0][2].n == 1 && pl.noz[0][2].w[0].state == PLAN_WIN_PENDING);
    for (; i <= 2100; i++) {
        s.t_sample_ns = (int64_t)i * MS;
        plan_step(&pl, 0, &s, (int64_t)i * MS, &out);
    }
    CHECK(pl.noz[0][2].n == 0); /* given up, and forgotten with its pass */
    CHECK(plan_windows_active(&pl, 0) == 0);

    /* below v_min nothing is planned or sprayed */
    plan_init(&pl, &c);
    memset(&s, 0, sizeof(s));
    s.vn_mps = 0.2;
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 0);
}

/* 9. A finished window stands for a stretch of one pass, not of the field. */
static void test_later_pass(void)
{
    plan_cfg_t c = default_cfg();
    prof_t p = {5.0, 5.0, 1e9, 0.0, 0.0};
    prof_t p2 = {5.0, 5.0, 1e9, -50.0, 0.0}; /* northbound again 10 s later, from n = 0 */
    plan_state_t s = state_at(&p, 0.0);
    plan_det_t d = weed(5.00, 0.30, 0.05);
    static plan_t pl;
    plan_out_t out;
    edges_t e;
    int i;

    plan_init(&pl, &c);
    plan_add_detection(&pl, &d, &s, 0);
    memset(&e, 0, sizeof(e));
    run(&pl, 0, &p, 0.0, 0.87, 10, 2, &e);
    CHECK(e.n_on == 1 && e.n_off == 1);
    CHECK(pl.noz[0][2].n == 1 && pl.noz[0][2].w[0].state == PLAN_WIN_DONE);

    /* same pass: the sprayed weed reported again, 2 cm off, changes nothing ... */
    s = state_at(&p, 0.87);
    d = weed(5.02, 0.30, 0.05);
    CHECK(plan_add_detection(&pl, &d, &s, 870 * MS) == 0);
    /* ... but a weed that only overlaps the sprayed stretch gets a window of its own */
    d = weed(5.35, 0.30, 0.25); /* [5.05, 5.65] against the finished [4.90, 5.10] */
    CHECK(plan_add_detection(&pl, &d, &s, 870 * MS) == 2); /* wide: nozzles 2 and 3 */
    run(&pl, 0, &p, 0.87, 0.5, 10, 2, &e);
    CHECK(e.n_on == 2 && e.n_off == 2);
    CHECK(e.t_on[1] - e.t_off[0] >= c.min_off_s - 1e-9);
    CHECK_NEAR(landing(&c, &p, e.t_off[1], c.lag_close_s), 5.65, 0.005);

    /* turn round and fly south along the next lane: the pass is over */
    memset(&s, 0, sizeof(s));
    s.vn_mps = -5.0;
    s.yaw_rad = 3.141592653589793;
    s.e_m = 2.0;
    for (i = 5000; i < 5010; i++) {
        s.n_m = 50.0 - 5.0 * (i - 5000) / 1000.0;
        s.t_sample_ns = (int64_t)i * MS;
        plan_step(&pl, 0, &s, (int64_t)i * MS, &out);
        CHECK(out.mask == 0);
    }
    CHECK(pl.noz[0][2].n == 0);

    /* the lane after that, northbound again and 4 m further east: another weed at the
     * same northing under the same nozzle must be sprayed like the first one */
    g_lane_e = 4.0;
    s = state_at(&p2, 10.0);
    d = weed(5.00, 4.30, 0.05);
    CHECK(plan_add_detection(&pl, &d, &s, 10000 * MS) == 1);
    memset(&e, 0, sizeof(e));
    run(&pl, 0, &p2, 10.0, 1.2, 10, 2, &e);
    CHECK(e.n_on == 1 && e.n_off == 1);
    CHECK_NEAR(landing(&c, &p2, e.t_on[0], c.lag_open_s), 4.90, 0.005);
    CHECK_NEAR(landing(&c, &p2, e.t_off[0], c.lag_close_s), 5.10, 0.005);
    g_lane_e = 0.0;
}

/* The sorter scene (config/sorter.yaml): 8 air jets 10 cm apart, fast valves, a belt
 * at 2 m/s. The bar's position is the belt travel. */
static plan_cfg_t belt_cfg(void)
{
    plan_cfg_t c = default_cfg();

    c.n_nozzles = 8;
    c.spacing_m = 0.10;
    c.band_m = 0.10;
    c.lag_open_s = 0.004;
    c.lag_close_s = 0.003;
    c.drift_tau_s = 0.015;
    c.margin_m = 0.005;
    c.gap_merge_m = 0.02;
    c.v_nom_mps = 2.0;
    c.v_min_mps = 0.2;
    c.min_on_s = 0.005;
    c.min_off_s = 0.005;
    return c;
}

/* 10. The belt stops for 1 s at 0.60 m and restarts. A defect beyond the stop (n 1.00,
 * nozzle 4 only, window [0.965, 1.035]) waits in full mode and is ejected after the
 * restart where planned. Time mode fired by the clock: its window passes during the
 * stop and nothing opens. A defect under the bar when the belt stops (n 0.64, window
 * [0.605, 0.675], open from 0.283 s) has its window closed at the stop, cause SLOW, and
 * not opened again: below v_min the planner does not eject, and a window it has closed
 * for that is finished (docs/SORTER.md). */
static void test_belt_stop(void)
{
    plan_cfg_t c = belt_cfg();
    prof_t p = {2.0, 0.0, 0.30, 0.0, 1.30};
    plan_state_t s = state_at(&p, 0.0);
    plan_det_t d = weed(1.00, 0.05, 0.03);
    static plan_t pl;
    edges_t e;

    plan_init(&pl, &c);
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 1);
    CHECK(pl.noz[0][4].n == 1 && pl.noz[0][3].n == 0 && pl.noz[0][5].n == 0);
    memset(&e, 0, sizeof(e));
    run(&pl, 0, &p, 0.0, 2.0, 10, 4, &e);
    CHECK(e.n_on == 1 && e.n_off == 1);
    CHECK(e.t_on[0] > p.t_resume);
    CHECK_NEAR(landing(&c, &p, e.t_on[0], c.lag_open_s), 0.965, 0.005);
    CHECK_NEAR(landing(&c, &p, e.t_off[0], c.lag_close_s), 1.035, 0.005);
    CHECK(e.cause_off[0] == PLAN_CAUSE_PLAN);

    plan_init(&pl, &c);
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 1);
    memset(&e, 0, sizeof(e));
    run(&pl, 2, &p, 0.0, 2.0, 10, 4, &e);
    CHECK(e.n_on == 0);
    CHECK(pl.noz[2][4].n == 0 || pl.noz[2][4].w[0].state == PLAN_WIN_DONE);

    d = weed(0.64, 0.05, 0.03);
    plan_init(&pl, &c);
    CHECK(plan_add_detection(&pl, &d, &s, 0) == 1);
    memset(&e, 0, sizeof(e));
    run(&pl, 0, &p, 0.0, 2.0, 10, 4, &e);
    CHECK(e.n_on == 1 && e.n_off == 1);
    CHECK(e.t_off[0] >= p.t_step && e.t_off[0] < p.t_step + 0.02);
    CHECK(e.cause_off[0] == PLAN_CAUSE_SLOW);
    CHECK(pl.noz[0][4].n == 0 || pl.noz[0][4].w[0].state == PLAN_WIN_DONE);

    /* a detection while the belt stands is not planned */
    s = state_at(&p, 0.5);
    d = weed(1.50, 0.05, 0.03);
    CHECK(plan_add_detection(&pl, &d, &s, 500 * MS) == 0);
}

/* 11. accel_gain: a vehicle accelerating at 2 m/s^2 from 3 m/s. Without the term `full`
 * assumes a constant speed over the valve lag and the drift, so the spray lands about
 * a (lag^2 / 2 + lag tau) = 1.8 cm past the edge (plus tick quantisation); with the
 * measured acceleration it lands on the edge. */
static double accel_landing_error(double gain)
{
    const double a = 2.0, v0 = 3.0, lag = 0.060;
    plan_cfg_t c = default_cfg();
    plan_accel_t est;
    plan_det_t d = weed(5.00, 0.30, 0.05);
    static plan_t pl;
    plan_state_t s;
    plan_out_t out;
    int i;

    c.accel_gain = gain;
    plan_init(&pl, &c);
    memset(&est, 0, sizeof(est));
    for (i = 0; i <= 2000; i++) {
        const double ts = (double)(i / 10 * 10) / 1000.0; /* 100 Hz samples */

        memset(&s, 0, sizeof(s));
        s.n_m = v0 * ts + 0.5 * a * ts * ts;
        s.e_m = 0.0;
        s.vn_mps = v0 + a * ts;
        s.t_sample_ns = (int64_t)llround(ts * 1e9);
        plan_accel_update(&est, &s, 0.15);
        if (i == 600) { /* the estimator has converged: the weed is seen now */
            d.n_m = 6.00;
            plan_add_detection(&pl, &d, &s, (int64_t)i * MS);
        }
        plan_step(&pl, 0, &s, (int64_t)i * MS, &out);
        if (i > 600 && ((out.set_mask >> 2) & 1u)) {
            const double tl = i / 1000.0 + lag;
            const double land = v0 * tl + 0.5 * a * tl * tl + (v0 + a * tl) * c.drift_tau_s;

            return land - (d.n_m - d.radius_m - c.margin_m);
        }
    }
    return 1e9;
}

static void test_accel_gain(void)
{
    double off = accel_landing_error(0.0);
    double on = accel_landing_error(1.0);

    CHECK(off > 0.015 && off < 0.03);   /* lands about 2 cm past the edge without the term */
    CHECK(fabs(on) < 0.01);             /* within 1 cm with it */
}

/* 12. the estimator: converges on a constant acceleration, ignores a repeated sample,
 * restarts after a gap. */
static void test_accel_estimator(void)
{
    plan_accel_t est;
    plan_state_t s;
    int i;

    memset(&est, 0, sizeof(est));
    for (i = 0; i <= 100; i++) {
        memset(&s, 0, sizeof(s));
        s.vn_mps = 3.0 + 2.0 * i * 0.01;
        s.t_sample_ns = (int64_t)i * 10 * MS;
        plan_accel_update(&est, &s, 0.15);
    }
    CHECK_NEAR(s.an_mps2, 2.0, 0.05);
    plan_accel_update(&est, &s, 0.15); /* the same sample again */
    CHECK_NEAR(s.an_mps2, 2.0, 0.05);
    s.vn_mps = NAN; /* a broken sample leaves the estimate as it is */
    s.t_sample_ns += 10 * MS;
    plan_accel_update(&est, &s, 0.15);
    CHECK_NEAR(s.an_mps2, 2.0, 0.05);
    s.vn_mps = 5.0 + 2.0 * 0.01; /* and the next good one carries on from the last good one */
    plan_accel_update(&est, &s, 0.15);
    CHECK_NEAR(s.an_mps2, 2.0, 0.1);
    s.t_sample_ns += 1000 * MS; /* a gap of 1 s */
    plan_accel_update(&est, &s, 0.15);
    CHECK_NEAR(s.an_mps2, 0.0, 1e-12);
}

int main(void)
{
    static const struct {
        const char *name;
        void (*fn)(void);
    } tests[] = {
        {"1 window geometry", test_window_geometry},
        {"2 band boundary", test_band_boundary},
        {"3 merging", test_merging},
        {"4 full, const 7 m/s", test_full_const},
        {"5 distance, off-nominal speed", test_distance_off_nominal},
        {"6 time, speed step", test_time_speed_step},
        {"7 stale snapshot and force_off", test_stale_and_force_off},
        {"8 heading change", test_heading_change},
        {"9 a later pass over the same northing", test_later_pass},
        {"10 sorter: the belt stops and restarts", test_belt_stop},
        {"11 accel_gain: landing while accelerating", test_accel_gain},
        {"12 acceleration estimator", test_accel_estimator},
    };
    size_t i;

    for (i = 0; i < sizeof(tests) / sizeof(tests[0]); i++) {
        int before = g_fail;

        tests[i].fn();
        printf("%s  test %s\n", g_fail == before ? "ok  " : "FAIL", tests[i].name);
    }
    printf("%d checks, %d failed\n", g_checks, g_fail);
    return g_fail ? 1 : 0;
}
