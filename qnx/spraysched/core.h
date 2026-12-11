/*
 * core.h - SpotOn executor core: everything the 1 ms tick decides.
 *
 * Wraps the planner (plan.h) with the safety rules of docs/SPEC.md section 8:
 * stale telemetry closes every valve, a silent detector triggers the selected
 * fallback, and commands start and stop runs. Pure C11 like plan.c, so the same
 * decisions are unit-tested on the host (tests/test_core.c) and run unchanged in
 * the QNX executor thread, which only adds the timer, the IPC and the devctl.
 */
#ifndef SPOTON_CORE_H
#define SPOTON_CORE_H

#include <stdint.h>

#include "../common/spoton_proto.h"
#include "plan.h"

typedef struct {
    plan_cfg_t plan;
    double     tel_timeout_s;   /* telemetry older than this closes every valve */
    double     hb_timeout_s;    /* detector heartbeat older than this is a detector failure */
    double     frames_stall_s;  /* heartbeat alive but frame counter frozen this long */
    int        tel_fresh_needed; /* fresh samples in a row needed to leave TEL_STALE */
    double     v_max_mps;       /* advisory above this speed */
    double     visible_ahead_m; /* how far ahead the camera first sees a weed */
    int        fallback;        /* FALLBACK_STOP or FALLBACK_BLANKET */
    /* Fallback "blanket" opens the nozzles only while the vehicle is between these north
     * coordinates, so that it does not spray the run-in, the run-out or the ground outside
     * the field. Off (blanket_bounded = 0) opens them wherever the vehicle moves. */
    int        blanket_bounded;
    double     blanket_n_min_m, blanket_n_max_m;
} core_cfg_t;

/* What the tick needs to know about the latest telemetry sample. */
typedef struct {
    int          valid;     /* a sample has been received */
    uint32_t     seq;       /* increments with every sample */
    int64_t      t_rx_ns;   /* arrival time on the tick's clock */
    plan_state_t state;
} core_tel_t;

typedef struct {
    core_cfg_t cfg;
    plan_t     plan;

    int      running;      /* between START_RUN and STOP_RUN */
    uint32_t run_id;
    int      fallback;
    int      all_off_req;  /* one-shot ALL_OFF command */
    int      boom_down;    /* set by the executor when the valve driver is unreachable */

    int      tel_stale, tel_fresh;
    uint32_t tel_last_seq;
    int      hb_seen, det_stale, blanket_on;
    int64_t  hb_last_ns, frames_change_ns;
    uint32_t hb_frames, hb_flags;

    /* outputs of the last tick */
    int      failsafe;     /* FAILSAFE_* */
    int      advisory;     /* ADVISORY_* bits */
    uint32_t ticks;
    double   tel_age_ms, hb_age_ms, v_mps, lookahead_need_m;
    uint32_t invariant_trips; /* ticks that ended with a valve open on stale telemetry */
} core_t;

void core_init(core_t *c, const core_cfg_t *cfg);

/* Commands (CMD_* in spoton_proto.h). */
void core_start_run(core_t *c, uint32_t run_id);
void core_stop_run(core_t *c);
void core_set_fallback(core_t *c, int fallback);
void core_all_off(core_t *c);

void core_on_heartbeat(core_t *c, int64_t now_ns, uint32_t frames_done, uint32_t flags);

/* Feed one detection. Ignored unless a run is active and telemetry is usable. */
int core_add_detection(core_t *c, const spot_det_t *d, const core_tel_t *tel, int64_t now_ns);

/* One executor tick: fills out[bank] with the changes to apply to each bank. */
void core_tick(core_t *c, const core_tel_t *tel, int64_t now_ns, plan_out_t out[PLAN_BANKS]);

void core_set_boom_down(core_t *c, int down);

/* Fill the planner-owned fields of a STATUS message. */
void core_fill_status(const core_t *c, spot_status_t *st);

/* For language bindings that treat core_t as an opaque buffer. */
uint32_t core_sizeof(void);

#endif /* SPOTON_CORE_H */
