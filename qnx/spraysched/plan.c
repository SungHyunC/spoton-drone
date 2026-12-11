/*
 * plan.c - SpotOn spray planning core (see plan.h and docs/SPEC.md section 7).
 *
 * Every window belongs to one nozzle of one bank and is an interval
 * [s_open, s_close] along the travel direction u it was planned for. The three
 * modes share the window geometry and differ only in the trigger:
 *
 *   full     - predict where spray commanded now would land, using the live
 *              velocity and the sample age, and fire on the nearest tick.
 *   distance - same idea with the last sample as-is and a lead distance fixed
 *              for the nominal speed.
 *   time     - compute fire times once, from the speed at detection time.
 *
 * No allocation, no I/O, no OS calls: safe for the 1 ms executor path.
 */
#include "plan.h"

#include <math.h>
#include <string.h>

#define NS_PER_S 1000000000.0
#define DEG2RAD  0.017453292519943295

typedef struct {
    double u_n, u_e; /* current travel direction */
    double speed;
    int    slow;     /* speed below v_min: do not spray */
    double p_n, p_e; /* last sample position */
    double x_n, x_e; /* position extrapolated to now (full mode) */
    double vn, ve;
    double an, ae; /* acceleration used by the prediction (accel_gain applied) */
    double cy, sy;
} kin_t;

static int64_t s_to_ns(double s)
{
    return (int64_t)(s * NS_PER_S);
}

static void kin_from_state(const plan_t *pl, const plan_state_t *s, int64_t now_ns, kin_t *k)
{
    const plan_cfg_t *c = &pl->cfg;
    double dt = (double)(now_ns - s->t_sample_ns) / NS_PER_S;

    if (dt < 0.0) dt = 0.0;
    if (dt > c->extrap_max_s) dt = c->extrap_max_s;

    k->vn = s->vn_mps;
    k->ve = s->ve_mps;
    k->cy = cos(s->yaw_rad);
    k->sy = sin(s->yaw_rad);
    k->speed = sqrt(k->vn * k->vn + k->ve * k->ve);
    k->slow = k->speed < c->v_min_mps;
    if (k->slow) {
        k->u_n = k->cy;
        k->u_e = k->sy;
    } else {
        k->u_n = k->vn / k->speed;
        k->u_e = k->ve / k->speed;
    }
    k->p_n = s->n_m;
    k->p_e = s->e_m;
    k->an = c->accel_gain * s->an_mps2;
    k->ae = c->accel_gain * s->ae_mps2;
    k->x_n = s->n_m + k->vn * dt + 0.5 * k->an * dt * dt;
    k->x_e = s->e_m + k->ve * dt + 0.5 * k->ae * dt * dt;
}

void plan_accel_update(plan_accel_t *a, plan_state_t *s, double tau_s)
{
    /* a NaN would stay in the estimate and reach the landing sum even at gain 0
     * (0 * NaN is NaN), so a non-finite sample leaves the estimator untouched */
    if (!isfinite(s->vn_mps) || !isfinite(s->ve_mps)) {
        s->an_mps2 = a->an;
        s->ae_mps2 = a->ae;
        return;
    }
    if (a->have) {
        double dt = (double)(s->t_sample_ns - a->t_ns) / NS_PER_S;

        if (dt > 0.0 && dt <= 0.5) {
            double alpha = dt / (tau_s + dt);

            a->an += alpha * ((s->vn_mps - a->vn) / dt - a->an);
            a->ae += alpha * ((s->ve_mps - a->ve) / dt - a->ae);
        } else if (dt != 0.0) {
            a->an = a->ae = 0.0; /* a gap or a sample from the past: start again */
        }
        if (dt == 0.0) { /* the same sample again: keep the estimate */
            s->an_mps2 = a->an;
            s->ae_mps2 = a->ae;
            return;
        }
    }
    a->have = 1;
    a->t_ns = s->t_sample_ns;
    a->vn = s->vn_mps;
    a->ve = s->ve_mps;
    s->an_mps2 = a->an;
    s->ae_mps2 = a->ae;
}

/* Body-frame nozzle offset rotated into NED: R(yaw) * [x_boom, y_k]. */
static void nozzle_offset(const plan_t *pl, const kin_t *k, int nz, double *off_n, double *off_e)
{
    const plan_cfg_t *c = &pl->cfg;
    double y = ((double)nz - (double)(c->n_nozzles - 1) / 2.0) * c->spacing_m;

    *off_n = k->cy * c->x_boom_m - k->sy * y;
    *off_e = k->sy * c->x_boom_m + k->cy * y;
}

/* Express an along-track coordinate of window `from` in the frame of direction (u_n, u_e). */
static double reproject(const plan_win_t *from, double s, double u_n, double u_e)
{
    double n = s * from->u_n - from->lat * from->u_e;
    double e = s * from->u_e + from->lat * from->u_n;

    return n * u_n + e * u_e;
}

static plan_tag_t make_tag(const plan_win_t *w, double planned_s)
{
    plan_tag_t t;

    t.window_id = w->id;
    t.planned_s_m = (float)planned_s;
    t.u_n = (float)w->u_n;
    t.u_e = (float)w->u_e;
    return t;
}

static int64_t time_mode_fire_ns(const plan_cfg_t *c, const plan_win_t *w, double s_edge, double lag_s)
{
    double dt = (s_edge - w->s_ref - w->v_ref * (lag_s + c->drift_tau_s)) / w->v_ref;

    return w->t_ref_ns + s_to_ns(dt);
}

/*
 * Would a command issued `ahead_s` from now be on time for the given edge?
 * With ahead_s = 0 this is the trigger itself.
 */
static int edge_due(const plan_t *pl, int mode, const plan_win_t *w, const kin_t *k, int nz,
                    int64_t now_ns, double s_edge, double lag_s, double ahead_s)
{
    const plan_cfg_t *c = &pl->cfg;
    double off_n, off_e, v_al, a_al, t_fly, s_now;

    if (mode == PLAN_MODE_TIME)
        return now_ns + s_to_ns(ahead_s) >= time_mode_fire_ns(c, w, s_edge, lag_s);

    nozzle_offset(pl, k, nz, &off_n, &off_e);
    v_al = k->vn * w->u_n + k->ve * w->u_e;

    if (mode == PLAN_MODE_DISTANCE) {
        s_now = (k->p_n + off_n) * w->u_n + (k->p_e + off_e) * w->u_e;
        return s_now + c->v_nom_mps * (lag_s + c->drift_tau_s) + v_al * ahead_s >= s_edge;
    }

    /* full: landing point of a command issued now, fired on the nearest tick */
    s_now = (k->x_n + off_n) * w->u_n + (k->x_e + off_e) * w->u_e;
    t_fly = lag_s + ahead_s + 0.5 * c->tick_s; /* from now until the valve has moved */
    a_al = k->an * w->u_n + k->ae * w->u_e;
    /* The vehicle travels v t + a t^2 / 2 until the valve has moved, and the spray then drifts
     * (v + a t) tau: the acceleration adds a (t^2 / 2 + t tau) to the constant-speed landing. */
    /* the constant-speed sum keeps its own order, so that gain 0 gives the same bits */
    return s_now + v_al * (lag_s + c->drift_tau_s + ahead_s + 0.5 * c->tick_s) +
               a_al * (0.5 * t_fly * t_fly + t_fly * c->drift_tau_s) >=
           s_edge;
}

static void remove_window(plan_nozzle_t *z, int i)
{
    if (i < z->n - 1)
        memmove(&z->w[i], &z->w[i + 1], (size_t)(z->n - 1 - i) * sizeof(z->w[0]));
    z->n--;
}

static void prune_done(plan_nozzle_t *z)
{
    int i, n = 0;

    for (i = 0; i < z->n; i++)
        if (z->w[i].state != PLAN_WIN_DONE)
            z->w[n++] = z->w[i];
    z->n = n;
}

/*
 * A finished window is kept so that a repeated report of a weed that has been sprayed
 * does not open the valve again. It stands for a stretch of one pass. Once the vehicle
 * travels in another direction that pass is over, and a later pass in the old direction
 * (the lane after the next one) meets other weeds at the same distance along the track:
 * a finished window left over from the earlier pass would swallow their reports. Forget
 * the finished windows of other headings.
 */
static void forget_other_passes(const plan_t *pl, plan_nozzle_t *z, const kin_t *k)
{
    int i, n = 0;

    for (i = 0; i < z->n; i++) {
        const plan_win_t *w = &z->w[i];

        if (w->state == PLAN_WIN_DONE && k->u_n * w->u_n + k->u_e * w->u_e < pl->cos_tol)
            continue;
        if (n != i) z->w[n] = z->w[i];
        n++;
    }
    z->n = n;
}

/* Absorb every pending window that overlaps window i or lies within gap_merge of it. */
static void coalesce(const plan_t *pl, plan_nozzle_t *z, int i)
{
    const double gap = pl->cfg.gap_merge_m;
    int j, changed = 1;

    while (changed) {
        plan_win_t *w = &z->w[i];

        changed = 0;
        for (j = 0; j < z->n; j++) {
            plan_win_t *o = &z->w[j];
            double a, b;

            if (j == i || o->state != PLAN_WIN_PENDING) continue;
            if (w->u_n * o->u_n + w->u_e * o->u_e < pl->cos_tol) continue;
            a = reproject(o, o->s_open, w->u_n, w->u_e);
            b = reproject(o, o->s_close, w->u_n, w->u_e);
            if (a > w->s_close + gap || b < w->s_open - gap) continue;
            if (w->state == PLAN_WIN_PENDING && a < w->s_open) w->s_open = a;
            if (b > w->s_close) w->s_close = b;
            remove_window(z, j);
            if (j < i) i--;
            changed = 1;
            break;
        }
    }
}

/* Returns 1 if a window was added or extended, 0 if nothing changed, -1 if the table is full. */
static int add_window(plan_t *pl, int bank, int nz, const plan_det_t *d, const kin_t *k,
                      uint32_t id, int64_t t_sample_ns)
{
    const plan_cfg_t *c = &pl->cfg;
    plan_nozzle_t *z = &pl->noz[bank][nz];
    const double half = d->radius_m + c->margin_m;
    double off_n, off_e;
    plan_win_t *w;
    int i;

    for (i = 0; i < z->n; i++) {
        double sc, a, b;

        w = &z->w[i];
        if (k->u_n * w->u_n + k->u_e * w->u_e < pl->cos_tol) continue;
        sc = d->n_m * w->u_n + d->e_m * w->u_e;
        a = sc - half;
        b = sc + half;
        if (w->state == PLAN_WIN_DONE) {
            /* sprayed already, if the finished window covers the weed itself: a repeated
             * report may differ by less than the margin. A weed that only overlaps the
             * sprayed stretch gets a window of its own. */
            if (sc - d->radius_m >= w->s_open && sc + d->radius_m <= w->s_close) return 0;
            continue;
        }
        if (a > w->s_close + c->gap_merge_m || b < w->s_open - c->gap_merge_m) continue;
        if (w->state == PLAN_WIN_OPEN) {
            if (b <= w->s_close) return 0;
            w->s_close = b; /* an open window can only grow at its far end */
        } else {
            if (a >= w->s_open && b <= w->s_close) return 0;
            if (a < w->s_open) w->s_open = a;
            if (b > w->s_close) w->s_close = b;
        }
        coalesce(pl, z, i);
        return 1;
    }

    if (z->n >= c->max_windows_per_nozzle) prune_done(z);
    if (z->n >= c->max_windows_per_nozzle) return -1;

    w = &z->w[z->n++];
    memset(w, 0, sizeof(*w));
    w->id = id;
    w->state = PLAN_WIN_PENDING;
    w->u_n = k->u_n;
    w->u_e = k->u_e;
    w->s_open = d->n_m * k->u_n + d->e_m * k->u_e - half;
    w->s_close = w->s_open + 2.0 * half;
    w->lat = -d->n_m * k->u_e + d->e_m * k->u_n;
    nozzle_offset(pl, k, nz, &off_n, &off_e);
    w->t_ref_ns = t_sample_ns;
    w->s_ref = (k->p_n + off_n) * k->u_n + (k->p_e + off_e) * k->u_e;
    w->v_ref = k->speed;
    return 1;
}

void plan_init(plan_t *pl, const plan_cfg_t *cfg)
{
    memset(pl, 0, sizeof(*pl));
    pl->cfg = *cfg;
    if (pl->cfg.n_nozzles < 1) pl->cfg.n_nozzles = 1;
    if (pl->cfg.n_nozzles > PLAN_MAX_NOZZLES) pl->cfg.n_nozzles = PLAN_MAX_NOZZLES;
    if (pl->cfg.max_windows_per_nozzle < 1 || pl->cfg.max_windows_per_nozzle > PLAN_MAX_WINDOWS)
        pl->cfg.max_windows_per_nozzle = PLAN_MAX_WINDOWS;
    pl->cos_tol = cos(pl->cfg.heading_tol_deg * DEG2RAD);
    pl->next_id = 1;
}

void plan_reset(plan_t *pl)
{
    plan_cfg_t cfg = pl->cfg;

    plan_init(pl, &cfg);
}

int plan_add_detection(plan_t *pl, const plan_det_t *d, const plan_state_t *s, int64_t now_ns)
{
    const plan_cfg_t *c = &pl->cfg;
    const double half = d->radius_m + c->margin_m;
    kin_t k;
    double lat, s_c;
    int nz, bank, touched = 0, full = 0;
    uint32_t id;

    if (d->cls != PLAN_CLS_WEED || d->conf < c->conf_min) return 0;
    kin_from_state(pl, s, now_ns, &k);
    if (k.slow) return 0;

    /* cross-track coordinates relative to the vehicle, w = (-u_e, u_n) */
    lat = -(d->n_m - k.p_n) * k.u_e + (d->e_m - k.p_e) * k.u_n;
    s_c = d->n_m * k.u_n + d->e_m * k.u_e;
    id = pl->next_id;

    for (nz = 0; nz < c->n_nozzles; nz++) {
        double off_n, off_e, lat_k, s_land;
        int changed = 0;

        nozzle_offset(pl, &k, nz, &off_n, &off_e);
        lat_k = -off_n * k.u_e + off_e * k.u_n;
        /* the margin around a weed holds across the track as it does along it: a weed
         * that ends within the margin of a band has that band's nozzle opened too */
        if (lat + half <= lat_k - c->band_m / 2.0) continue;
        if (lat - half >= lat_k + c->band_m / 2.0) continue;

        /* where spray commanded right now would land (full-mode prediction) */
        s_land = (k.x_n + off_n) * k.u_n + (k.x_e + off_e) * k.u_e +
                 k.speed * (c->lag_open_s + c->drift_tau_s);
        if (s_land >= s_c + half) {
            pl->windows_missed++;
            continue;
        }

        for (bank = 0; bank < PLAN_BANKS; bank++) {
            int r = add_window(pl, bank, nz, d, &k, id, s->t_sample_ns);

            if (r < 0) full = 1;
            if (r > 0) changed = 1;
        }
        if (changed) {
            touched++;
            if (s_land >= s_c - half) pl->windows_late++;
        }
    }

    if (touched) {
        pl->next_id++;
        pl->windows_created++;
    }
    if (full) {
        pl->windows_dropped++;
        return -1;
    }
    return touched;
}

/* The pending window that follows window i most closely along the track, or -1. */
static int next_pending(const plan_t *pl, const plan_nozzle_t *z, int i)
{
    const plan_win_t *w = &z->w[i];
    double best = 0.0;
    int j, found = -1;

    for (j = 0; j < z->n; j++) {
        const plan_win_t *o = &z->w[j];
        double a;

        if (j == i || o->state != PLAN_WIN_PENDING) continue;
        if (w->u_n * o->u_n + w->u_e * o->u_e < pl->cos_tol) continue;
        a = reproject(o, o->s_open, w->u_n, w->u_e);
        if (a < w->s_open) continue;
        if (found < 0 || a < best) {
            best = a;
            found = j;
        }
    }
    return found;
}

void plan_step(plan_t *pl, int bank, const plan_state_t *s, int64_t now_ns, plan_out_t *out)
{
    const plan_cfg_t *c = &pl->cfg;
    const int mode = c->mode[bank];
    const int64_t min_on_ns = s_to_ns(c->min_on_s);
    const int64_t min_off_ns = s_to_ns(c->min_off_s);
    const int64_t drop_ns = s_to_ns(c->heading_drop_s);
    kin_t k;
    int nz, i;

    memset(out, 0, sizeof(*out));
    out->cause = PLAN_CAUSE_PLAN;
    kin_from_state(pl, s, now_ns, &k);

    for (nz = 0; nz < c->n_nozzles; nz++) {
        plan_nozzle_t *z = &pl->noz[bank][nz];
        const uint32_t bit = 1u << nz;
        const int was_on = (pl->on_mask[bank] & bit) != 0;
        const int off_rest = !was_on && z->edge_seen && now_ns - z->t_off_ns < min_off_ns;
        int want = 0, have_open_tag = 0, have_close_tag = 0, slow_close = 0;
        plan_tag_t open_tag, close_tag;

        memset(&open_tag, 0, sizeof(open_tag));
        memset(&close_tag, 0, sizeof(close_tag));
        forget_other_passes(pl, z, &k);

        for (i = 0; i < z->n; i++) {
            plan_win_t *w = &z->w[i];
            int on_due, off_due;

            if (w->state == PLAN_WIN_DONE) continue;

            if (k.u_n * w->u_n + k.u_e * w->u_e < pl->cos_tol) {
                /* not travelling along this window: do not execute it */
                if (w->state == PLAN_WIN_OPEN) {
                    w->state = PLAN_WIN_PENDING;
                    close_tag = make_tag(w, w->s_close);
                    have_close_tag = 1;
                }
                if (w->t_mismatch_ns == 0)
                    w->t_mismatch_ns = now_ns != 0 ? now_ns : 1;
                else if (now_ns - w->t_mismatch_ns > drop_ns)
                    w->state = PLAN_WIN_DONE;
                continue;
            }
            w->t_mismatch_ns = 0;

            off_due = edge_due(pl, mode, w, &k, nz, now_ns, w->s_close, c->lag_close_s, 0.0);
            if (w->state == PLAN_WIN_PENDING) {
                if (off_due) {
                    w->state = PLAN_WIN_DONE; /* passed without spraying */
                    continue;
                }
                on_due = edge_due(pl, mode, w, &k, nz, now_ns, w->s_open, c->lag_open_s, 0.0);
                if (!on_due || k.slow || off_rest) continue;
                w->state = PLAN_WIN_OPEN;
                if (!have_open_tag) {
                    open_tag = make_tag(w, w->s_open);
                    have_open_tag = 1;
                }
            }

            /* window is open */
            if (k.slow) {
                w->state = PLAN_WIN_DONE;
                close_tag = make_tag(w, w->s_close);
                have_close_tag = 1;
                slow_close = 1;
                continue;
            }
            if (off_due) {
                /* closing now would force a re-open inside min_off: spray through instead */
                int j = next_pending(pl, z, i);

                if (j >= 0 && edge_due(pl, mode, &z->w[j], &k, nz, now_ns, z->w[j].s_open,
                                       c->lag_open_s, c->min_off_s)) {
                    double b = reproject(&z->w[j], z->w[j].s_close, w->u_n, w->u_e);

                    if (b > w->s_close) w->s_close = b;
                    if (mode == PLAN_MODE_TIME) {
                        /* keep the neighbour's own close time */
                        w->t_ref_ns = z->w[j].t_ref_ns;
                        w->s_ref = reproject(&z->w[j], z->w[j].s_ref, w->u_n, w->u_e);
                        w->v_ref = z->w[j].v_ref;
                    }
                    z->w[j].state = PLAN_WIN_DONE;
                    want = 1;
                    continue;
                }
                w->state = PLAN_WIN_DONE;
                close_tag = make_tag(w, w->s_close);
                have_close_tag = 1;
                continue;
            }
            want = 1;
        }

        if (have_close_tag) {
            z->close_tag = close_tag;
            z->close_cause = slow_close ? PLAN_CAUSE_SLOW : PLAN_CAUSE_PLAN;
        }
        /* valve protection: once open, stay open for at least min_on */
        if (!want && was_on && z->on_by_plan && now_ns - z->t_on_ns < min_on_ns) want = 1;

        if (want) out->mask |= bit;
        if (want && !was_on) {
            out->set_mask |= bit;
            out->tag[nz] = open_tag;
            z->t_on_ns = now_ns;
            z->on_by_plan = 1;
        } else if (!want && was_on) {
            out->clr_mask |= bit;
            out->tag[nz] = z->close_tag;
            if (z->close_cause != PLAN_CAUSE_PLAN) out->cause = z->close_cause;
            memset(&z->close_tag, 0, sizeof(z->close_tag));
            z->close_cause = PLAN_CAUSE_PLAN;
            z->t_off_ns = now_ns;
            z->edge_seen = 1;
            z->on_by_plan = 0;
        }
    }
    pl->on_mask[bank] = out->mask;
}

void plan_force_off(plan_t *pl, int bank, int cause, plan_out_t *out)
{
    int nz, i;

    memset(out, 0, sizeof(*out));
    out->cause = cause;
    out->clr_mask = pl->on_mask[bank];
    for (nz = 0; nz < pl->cfg.n_nozzles; nz++) {
        plan_nozzle_t *z = &pl->noz[bank][nz];

        for (i = 0; i < z->n; i++) {
            if (z->w[i].state != PLAN_WIN_OPEN) continue;
            /* back to pending: it re-opens if still in range when the fault clears */
            z->w[i].state = PLAN_WIN_PENDING;
            out->tag[nz] = make_tag(&z->w[i], z->w[i].s_close);
        }
        z->on_by_plan = 0;
        memset(&z->close_tag, 0, sizeof(z->close_tag));
        z->close_cause = PLAN_CAUSE_PLAN;
    }
    pl->on_mask[bank] = 0;
}

void plan_blanket(plan_t *pl, int bank, plan_out_t *out)
{
    const uint32_t all = (1u << pl->cfg.n_nozzles) - 1u;
    int nz;

    memset(out, 0, sizeof(*out));
    out->cause = PLAN_CAUSE_BLANKET;
    out->mask = all;
    out->set_mask = all & ~pl->on_mask[bank];
    for (nz = 0; nz < pl->cfg.n_nozzles; nz++)
        if (out->set_mask & (1u << nz)) pl->noz[bank][nz].on_by_plan = 0;
    pl->on_mask[bank] = all;
}

uint32_t plan_windows_active(const plan_t *pl, int bank)
{
    uint32_t n = 0;
    int nz, i;

    for (nz = 0; nz < pl->cfg.n_nozzles; nz++)
        for (i = 0; i < pl->noz[bank][nz].n; i++)
            if (pl->noz[bank][nz].w[i].state != PLAN_WIN_DONE) n++;
    return n;
}

double plan_lookahead_need_m(const plan_t *pl, double speed_mps)
{
    const plan_cfg_t *c = &pl->cfg;

    return speed_mps * (c->lag_open_s + c->drift_tau_s) + c->margin_m;
}
