/* clocksync: see clocksync.h. Pure C. */
#include "clocksync.h"

#include <string.h>

#define SKEW_LIMIT      0.05                /* clocks further apart than 5 % are not believed */
#define RESET_JUMP_NS   500000000LL         /* offset jump that means the source restarted */

void clocksync_init(clocksync_t *cs, int64_t block_ns)
{
    memset(cs, 0, sizeof(*cs));
    cs->block_ns = block_ns > 0 ? block_ns : 500000000LL;
}

static void restart(clocksync_t *cs)
{
    int64_t block = cs->block_ns;
    uint32_t resets = cs->resets + 1;

    clocksync_init(cs, block);
    cs->resets = resets;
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

        if (cs->n_done >= 2) {
            int last = cs->n_done - 1;
            int64_t dt = cs->min_t_ns[last] - cs->min_t_ns[0];
            if (dt > 0) {
                double s = (double)(cs->min_o_ns[last] - cs->min_o_ns[0]) / (double)dt;
                if (s > SKEW_LIMIT) s = SKEW_LIMIT;
                if (s < -SKEW_LIMIT) s = -SKEW_LIMIT;
                cs->skew = (cs->n_done == 2) ? s : cs->skew + 0.5 * (s - cs->skew);
            }
        }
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

int64_t clocksync_update(clocksync_t *cs, int64_t t_rx_ns, int64_t t_src_ns)
{
    int64_t o = t_rx_ns - t_src_ns;

    if (cs->valid) {
        int64_t d = o - clocksync_offset_at(cs, t_rx_ns);
        if (d > RESET_JUMP_NS || d < -RESET_JUMP_NS || t_rx_ns < cs->blk_start_ns)
            restart(cs);
    }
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
