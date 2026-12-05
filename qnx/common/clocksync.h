/*
 * clocksync: map a remote clock (PX4 boot time) onto the local CLOCK_MONOTONIC.
 *
 * Every telemetry sample gives one observation  o = t_rx_local - t_src.  The
 * transport delay is never negative, so the smallest recent o is the best
 * estimate of the clock offset. The two clocks also run at slightly different
 * rates (the PX4 SIH clock was measured about 2 % slow against the wall clock),
 * so a plain sliding minimum is biased by rate * window. This estimator keeps
 * per-block minima, estimates the rate from them and projects every minimum to
 * "now" before taking the smallest.
 *
 * Pure C, no OS dependencies: built with qcc for the QNX bridge and with the
 * host compiler for the unit test (tests/test_clocksync.c).
 */
#ifndef SPOTON_CLOCKSYNC_H
#define SPOTON_CLOCKSYNC_H

#include <stdint.h>

#define CLOCKSYNC_BLOCKS 4

typedef struct {
    int64_t block_ns;                 /* length of one block */
    int64_t blk_start_ns;             /* local time the current block started */
    int64_t cur_o_ns, cur_t_ns;       /* best observation in the current block */
    double  cur_key;                  /* its rate-corrected value */
    int     cur_n;
    int64_t min_o_ns[CLOCKSYNC_BLOCKS];   /* finished blocks, oldest first */
    int64_t min_t_ns[CLOCKSYNC_BLOCKS];
    int     n_done;
    double  skew;                     /* d(offset) / d(local time) */
    int64_t offset_ns;                /* last estimate: local = src + offset */
    int     valid;
    uint32_t resets;
} clocksync_t;

void clocksync_init(clocksync_t *cs, int64_t block_ns);

/* Feed one sample; returns the offset estimate at t_rx_ns (local = src + offset). */
int64_t clocksync_update(clocksync_t *cs, int64_t t_rx_ns, int64_t t_src_ns);

/* Offset estimate projected to local time t_ns (no new sample). */
int64_t clocksync_offset_at(const clocksync_t *cs, int64_t t_ns);

#endif
