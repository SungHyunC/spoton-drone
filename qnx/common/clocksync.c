/* clocksync: see clocksync.h. Pure C. */
#include "clocksync.h"

#include <string.h>

#define SKEW_LIMIT       1e-3           /* clocks further apart than 0.1 % are not believed */
#define RESET_JUMP_NS    500000000LL    /* offset jump that means the source restarted */
#define FLOOR_TOL_NS     1.0e6          /* a block this close to the floor line reached the floor */
#define FIT_MIN_POINTS   5              /* blocks on the floor needed for a rate, */
#define FIT_MIN_SPAN_NS  8.0e9          /* and the time they must span */

void clocksync_init(clocksync_t *cs, int64_t block_ns)
{
    memset(cs, 0, sizeof(*cs));
    cs->block_ns = block_ns > 0 ? block_ns : CLOCKSYNC_BLOCK_NS;
}

size_t clocksync_sizeof(void)
{
    return sizeof(clocksync_t);
}

/* Forget every observation. What kind the estimator is built from is the caller's. */
static void restart(clocksync_t *cs, int synced)
{
    int64_t block = cs->block_ns, last_sent = cs->last_sent_ns;
    uint32_t resets = cs->resets + 1;

    clocksync_init(cs, block);
    cs->resets = resets;
    cs->synced = synced;
    cs->last_sent_ns = last_sent;
}

/*
 * Drift rate from the finished blocks. Their minima lie on the floor line or above it
 * (a block is above it when the link was slow for all of that block).
 *
 * 1. The line that stays under all of them and is closest to them in total is the edge
 *    of their lower convex hull below the mean time (the linear-programming estimate of
 *    clock skew from one-way delays: Moon, Skelly and Towsley, INFOCOM 1999).
 * 2. A least-squares line through the minima within FLOOR_TOL_NS of that edge uses
 *    every block that reached the floor and none that did not.
 *
 * Until enough blocks span enough time the rate stays as it was (zero at the start):
 * a rate from a few neighbouring blocks would do more harm than none.
 */
static void fit_skew(clocksync_t *cs)
{
    double x[CLOCKSYNC_BLOCKS], y[CLOCKSYNC_BLOCKS];
    double x_mean = 0.0, slope0, dx, mx = 0.0, my = 0.0, sxx = 0.0, sxy = 0.0, x_lo = 0.0, x_hi = 0.0;
    int hull[CLOCKSYNC_BLOCKS], on_floor[CLOCKSYNC_BLOCKS];
    int n = cs->n_done, m = 0, k = 0, used = 0, i;

    if (n < FIT_MIN_POINTS) return;
    for (i = 0; i < n; i++) {
        x[i] = (double)(cs->min_t_ns[i] - cs->min_t_ns[0]);
        y[i] = (double)(cs->min_o_ns[i] - cs->min_o_ns[0]);
        x_mean += x[i] / n;
    }
    for (i = 0; i < n; i++) { /* lower hull of points whose x increases */
        while (m >= 2) {
            int a = hull[m - 2], b = hull[m - 1];

            if ((x[b] - x[a]) * (y[i] - y[a]) - (y[b] - y[a]) * (x[i] - x[a]) > 0.0) break;
            m--;
        }
        hull[m++] = i;
    }
    while (k < m - 2 && x[hull[k + 1]] < x_mean) k++;
    dx = x[hull[k + 1]] - x[hull[k]];
    if (dx <= 0.0) return;
    slope0 = (y[hull[k + 1]] - y[hull[k]]) / dx;

    for (i = 0; i < n; i++) {
        on_floor[i] = y[i] - (y[hull[k]] + slope0 * (x[i] - x[hull[k]])) <= FLOOR_TOL_NS;
        if (!on_floor[i]) continue;
        if (used == 0) x_lo = x[i];
        x_hi = x[i];
        mx += x[i];
        my += y[i];
        used++;
    }
    if (used < FIT_MIN_POINTS || x_hi - x_lo < FIT_MIN_SPAN_NS) return;
    mx /= used;
    my /= used;
    for (i = 0; i < n; i++) {
        if (!on_floor[i]) continue;
        sxx += (x[i] - mx) * (x[i] - mx);
        sxy += (x[i] - mx) * (y[i] - my);
    }
    if (sxx <= 0.0) return;
    cs->skew = sxy / sxx;
    if (cs->skew > SKEW_LIMIT) cs->skew = SKEW_LIMIT;
    if (cs->skew < -SKEW_LIMIT) cs->skew = -SKEW_LIMIT;
    cs->fit_points = used;
}

static void close_block(clocksync_t *cs)
{
    if (cs->cur_n > 0) {
        if (cs->n_done == CLOCKSYNC_BLOCKS) {
            memmove(&cs->min_o_ns[0], &cs->min_o_ns[1], sizeof(int64_t) * (CLOCKSYNC_BLOCKS - 1));
            memmove(&cs->min_t_ns[0], &cs->min_t_ns[1], sizeof(int64_t) * (CLOCKSYNC_BLOCKS - 1));
            cs->n_done--;
        }
        cs->min_o_ns[cs->n_done] = cs->cur_o_ns;
        cs->min_t_ns[cs->n_done] = cs->cur_t_ns;
        cs->n_done++;
        /* Aged stamps would bend the rate (a run of them looks like drift), so only
         * observations stamped at send are trusted with it. */
        if (cs->synced) fit_skew(cs);
    }
    cs->cur_n = 0;
}

int64_t clocksync_offset_at(const clocksync_t *cs, int64_t t_ns)
{
    int have = 0;
    double best = 0.0;

    for (int i = 0; i < cs->n_done; i++) {
        double v = (double)cs->min_o_ns[i] + cs->skew * (double)(t_ns - cs->min_t_ns[i]);
        if (!have || v < best) { best = v; have = 1; }
    }
    if (cs->cur_n > 0) {
        double v = (double)cs->cur_o_ns + cs->skew * (double)(t_ns - cs->cur_t_ns);
        if (!have || v < best) { best = v; have = 1; }
    }
    return have ? (int64_t)best : cs->offset_ns;
}

/* 1 if this observation is so far from the estimate that the source must have restarted. */
static int jumped(const clocksync_t *cs, int64_t t_rx_ns, int64_t o)
{
    int64_t d;

    if (!cs->valid) return 0;
    d = o - clocksync_offset_at(cs, t_rx_ns);
    return d > RESET_JUMP_NS || d < -RESET_JUMP_NS || t_rx_ns < cs->blk_start_ns;
}

static int64_t update(clocksync_t *cs, int64_t t_rx_ns, int64_t o)
{
    if (!cs->valid) {
        cs->valid = 1;
        cs->blk_start_ns = t_rx_ns;
    } else if (t_rx_ns - cs->blk_start_ns >= cs->block_ns) {
        close_block(cs);
        cs->blk_start_ns = t_rx_ns;
    }

    /* inside a block compare rate-corrected values, so drift does not pick the oldest */
    double key = (double)o - cs->skew * (double)(t_rx_ns - cs->blk_start_ns);
    if (cs->cur_n == 0 || key < cs->cur_key) {
        cs->cur_key = key;
        cs->cur_o_ns = o;
        cs->cur_t_ns = t_rx_ns;
    }
    cs->cur_n++;

    cs->offset_ns = clocksync_offset_at(cs, t_rx_ns);
    return cs->offset_ns;
}

int64_t clocksync_observe(clocksync_t *cs, int64_t t_rx_ns, int64_t t_src_ns, int kind)
{
    int64_t o = t_rx_ns - t_src_ns;

    if (kind == CLOCKSYNC_SENT) {
        /* the first one after a time without them starts the model over: floors from
         * aged stamps must not be mixed into it */
        if (!cs->valid) cs->synced = 1;
        else if (!cs->synced || jumped(cs, t_rx_ns, o)) restart(cs, 1);
        cs->last_sent_ns = t_rx_ns;
        return update(cs, t_rx_ns, o);
    }

    if (jumped(cs, t_rx_ns, o)) {
        restart(cs, 0); /* the source restarted: its SENT messages will follow */
    } else if (cs->synced) {
        if (t_rx_ns - cs->last_sent_ns <= CLOCKSYNC_STALE_NS) {
            cs->offset_ns = clocksync_offset_at(cs, t_rx_ns);
            return cs->offset_ns;
        }
        /* The SENT messages stopped. What they taught stays (floor and rate); from
         * here on the samples' stamps are observations as well. */
        cs->synced = 0;
    }
    return update(cs, t_rx_ns, o);
}
