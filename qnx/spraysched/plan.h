/*
 * plan.h - SpotOn spray planning core.
 *
 * Turns weed detections into per-nozzle distance windows and decides, once per
 * tick, which nozzles must be open. Pure C11 with no OS headers, no dynamic
 * allocation and no I/O, so the same code runs in the QNX executor and in host
 * unit tests (tests/test_plan.c).
 *
 * Frames and units follow docs/SPEC.md section 6: PX4 local NED, metres,
 * seconds; times passed in are int64 nanoseconds on one monotonic clock.
 */
#ifndef SPOTON_PLAN_H
#define SPOTON_PLAN_H

#include <stdint.h>

#define PLAN_BANKS       3
#define PLAN_MAX_NOZZLES 8
#define PLAN_MAX_WINDOWS 64

enum { PLAN_MODE_FULL = 0, PLAN_MODE_DISTANCE = 1, PLAN_MODE_TIME = 2 };
enum { PLAN_WIN_PENDING = 0, PLAN_WIN_OPEN = 1, PLAN_WIN_DONE = 2 };

/* Edge causes produced by the planner; values match CAUSE_* in spoton_proto.h. */
enum { PLAN_CAUSE_PLAN = 0, PLAN_CAUSE_BLANKET = 6, PLAN_CAUSE_SLOW = 8 };

#define PLAN_CLS_WEED 1

typedef struct {
    int    n_nozzles;              /* 1..PLAN_MAX_NOZZLES */
    int    max_windows_per_nozzle; /* 1..PLAN_MAX_WINDOWS */
    int    mode[PLAN_BANKS];       /* PLAN_MODE_* per bank */
    double spacing_m, band_m, x_boom_m;
    double tick_s;
    double lag_open_s, lag_close_s, drift_tau_s;
    double margin_m, gap_merge_m;
    double v_nom_mps, v_min_mps;
    double min_on_s, min_off_s;
    double heading_tol_deg, heading_drop_s;
    double extrap_max_s;
    double conf_min;
    /* full mode only: share of the measured acceleration the prediction uses (0 = off,
     * the default; 1 = all of it). See plan_accel_update(). */
    double accel_gain;
} plan_cfg_t;

/* Latest vehicle sample. t_sample_ns is the sample time on the caller's clock. */
typedef struct {
    double  n_m, e_m;
    double  vn_mps, ve_mps;
    double  yaw_rad;
    int64_t t_sample_ns;
    double  an_mps2, ae_mps2; /* acceleration estimate, 0 if unknown (see plan_accel_update) */
} plan_state_t;

typedef struct {
    double   n_m, e_m, radius_m, conf;
    uint32_t det_id;
    int      cls;
} plan_det_t;

typedef struct {
    uint32_t id;
    uint8_t  state;         /* PLAN_WIN_* */
    double   u_n, u_e;      /* travel direction the window was planned for */
    double   s_open, s_close; /* along-track interval: s(x) = x . u */
    double   lat;           /* cross-track coordinate of the window: x . w, w = (-u_e, u_n) */
    int64_t  t_mismatch_ns; /* when the heading first disagreed with u (0 = agrees) */
    /* time mode only: nozzle position and speed when the window was created */
    int64_t  t_ref_ns;
    double   s_ref, v_ref;
} plan_win_t;

typedef struct {
    uint32_t window_id;
    float    planned_s_m, u_n, u_e;
} plan_tag_t;

typedef struct {
    plan_win_t w[PLAN_MAX_WINDOWS];
    int        n;
    int64_t    t_on_ns, t_off_ns;   /* last commanded edges (for min on / min off) */
    uint8_t    edge_seen;           /* t_off_ns is valid */
    uint8_t    on_by_plan;          /* opened by a window (not by blanket) */
    int        close_cause;         /* cause of the pending close edge */
    plan_tag_t close_tag;           /* tag of the window that closed last */
} plan_nozzle_t;

/* Result of one step for one bank. set_mask/clr_mask are the changes to apply. */
typedef struct {
    uint32_t   mask;     /* nozzles that must be open after this step */
    uint32_t   set_mask; /* nozzles to open now */
    uint32_t   clr_mask; /* nozzles to close now */
    int        cause;    /* cause for the edges in this step */
    plan_tag_t tag[PLAN_MAX_NOZZLES]; /* valid for bits in set_mask | clr_mask */
} plan_out_t;

typedef struct {
    plan_cfg_t    cfg;
    double        cos_tol;
    plan_nozzle_t noz[PLAN_BANKS][PLAN_MAX_NOZZLES];
    uint32_t      on_mask[PLAN_BANKS];
    uint32_t      next_id;
    /* self-diagnostic counters */
    uint32_t windows_created, windows_late, windows_missed, windows_dropped;
} plan_t;

void plan_init(plan_t *pl, const plan_cfg_t *cfg);
void plan_reset(plan_t *pl);

/*
 * Add one detection to every bank. Returns the number of nozzles that got a new
 * or extended window (0 if the detection was ignored), or -1 if a window had to
 * be dropped because a nozzle's table was full.
 */
int plan_add_detection(plan_t *pl, const plan_det_t *d, const plan_state_t *s, int64_t now_ns);

/* Decide the nozzle mask of one bank for this tick. */
void plan_step(plan_t *pl, int bank, const plan_state_t *s, int64_t now_ns, plan_out_t *out);

/* Close every nozzle of a bank now. Open windows go back to pending. */
void plan_force_off(plan_t *pl, int bank, int cause, plan_out_t *out);

/* Open every nozzle of a bank now (operator-selected blanket fallback). */
void plan_blanket(plan_t *pl, int bank, plan_out_t *out);

/* Number of windows of a bank that are pending or open. */
uint32_t plan_windows_active(const plan_t *pl, int bank);

/*
 * Acceleration estimate from successive velocity samples: the finite difference of the
 * velocity, low-passed with time constant tau_s. Call once per telemetry sample, in
 * order; it fills s->an_mps2 and s->ae_mps2. A gap longer than 0.5 s or a sample that
 * goes back in time restarts the estimate at 0. A non-finite velocity sample is ignored.
 */
typedef struct {
    int     have;
    int64_t t_ns;
    double  vn, ve, an, ae;
} plan_accel_t;

void plan_accel_update(plan_accel_t *a, plan_state_t *s, double tau_s);

/* Along-track distance needed between seeing a weed and commanding the valve. */
double plan_lookahead_need_m(const plan_t *pl, double speed_mps);

#endif /* SPOTON_PLAN_H */
