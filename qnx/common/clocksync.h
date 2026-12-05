/*
 * clocksync: map a remote clock (the autopilot's boot time) onto the local CLOCK_MONOTONIC.
 *
 * Every time-stamped message from the remote side gives one observation
 *
 *     o = t_rx_local - t_src = offset + age + delay
 *
 * `delay` is the transport delay. `age` is how old the stamp already was when the
 * message left. Neither is ever negative, so the clock offset is the floor under the
 * observations. Two crystal clocks also drift apart at a steady rate, so that floor is a
 * straight line and not a constant.
 *
 * There are two kinds of observation:
 *
 *   CLOCKSYNC_SENT    the message was stamped as it was sent (MAVLink TIMESYNC): age is
 *                     zero. These define the clock model. The estimator keeps the
 *                     least-delayed one of every block (1 s) for the last
 *                     CLOCKSYNC_BLOCKS blocks, fits the drift rate to the blocks that
 *                     reached the floor, and reports the lowest of all of them, carried
 *                     forward to "now" at that rate.
 *   CLOCKSYNC_SAMPLE  the stamp is that of the data in the message (a position sample).
 *                     The sample can be several milliseconds old when its message
 *                     leaves, and for many seconds in a row: with PX4 we saw every
 *                     position message carry a sample one scheduling step (4 ms) old for
 *                     most of a flight. While SENT observations arrive these stamps are
 *                     not used as observations at all. Without them (none for
 *                     CLOCKSYNC_STALE_NS) the estimator falls back to the floor under
 *                     the samples' stamps and learns no drift rate from them: it then
 *                     cannot tell samples that are always aged from a clock that is
 *                     ahead.
 *
 * The memory is long on purpose: the floor does not move when the link is slow for a
 * while (a burst of other traffic), because the blocks from before still hold it.
 *
 * Pure C, no OS dependencies: built with qcc for the QNX bridge and with the host
 * compiler for the unit test (tests/test_clocksync.c).
 */
#ifndef SPOTON_CLOCKSYNC_H
#define SPOTON_CLOCKSYNC_H

#include <stddef.h>
#include <stdint.h>

#define CLOCKSYNC_BLOCKS   64
#define CLOCKSYNC_BLOCK_NS 1000000000LL   /* default block length */
#define CLOCKSYNC_STALE_NS 2000000000LL   /* no SENT observation for this long: fall back */

#define CLOCKSYNC_SAMPLE 0
#define CLOCKSYNC_SENT   1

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
    int     fit_points;               /* blocks the last rate fit used, 0 = no fit yet */
    int64_t offset_ns;                /* last estimate: local = src + offset */
    int     valid;
    int     synced;                   /* 1: SENT observations are arriving; only they are used */
    int64_t last_sent_ns;             /* local time of the last SENT observation */
    uint32_t resets;                  /* times the estimator started over */
} clocksync_t;

/* block_ns <= 0 selects CLOCKSYNC_BLOCK_NS. */
void clocksync_init(clocksync_t *cs, int64_t block_ns);

/*
 * Feed one observation of the given kind; returns the offset estimate at t_rx_ns
 * (local = src + offset). t_rx_ns must not go backwards.
 */
int64_t clocksync_observe(clocksync_t *cs, int64_t t_rx_ns, int64_t t_src_ns, int kind);

/* Offset estimate projected to local time t_ns (no new observation). */
int64_t clocksync_offset_at(const clocksync_t *cs, int64_t t_ns);

/* sizeof(clocksync_t), for callers that cannot see the type (the Python wrapper). */
size_t clocksync_sizeof(void);

#endif
