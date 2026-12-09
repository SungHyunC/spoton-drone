/*
 * core.c - SpotOn executor core (see core.h and docs/SPEC.md sections 4.2 and 8).
 *
 * No allocation, no I/O, no OS calls.
 */
#include "core.h"

#include <math.h>
#include <string.h>

#define NS_PER_MS 1000000.0
#define NS_PER_S  1000000000.0

void core_init(core_t *c, const core_cfg_t *cfg)
{
    memset(c, 0, sizeof(*c));
    c->cfg = *cfg;
    if (c->cfg.tel_fresh_needed < 1) c->cfg.tel_fresh_needed = 1;
    c->fallback = cfg->fallback;
    c->tel_stale = 1; /* nothing received yet */
    c->det_stale = 1;
    plan_init(&c->plan, &cfg->plan);
}

void core_start_run(core_t *c, uint32_t run_id)
{
    plan_reset(&c->plan); /* windows and counters; valves are closed by the next tick */
    c->run_id = run_id;
    c->running = 1;
    c->all_off_req = 1;
}

void core_stop_run(core_t *c)
{
    c->running = 0;
}

void core_set_fallback(core_t *c, int fallback)
{
    c->fallback = fallback == FALLBACK_BLANKET ? FALLBACK_BLANKET : FALLBACK_STOP;
}

void core_all_off(core_t *c)
{
    c->all_off_req = 1;
}

void core_set_boom_down(core_t *c, int down)
{
    c->boom_down = down != 0;
}

void core_on_heartbeat(core_t *c, int64_t now_ns, uint32_t frames_done, uint32_t flags)
{
    if (!c->hb_seen || frames_done != c->hb_frames) c->frames_change_ns = now_ns;
    c->hb_seen = 1;
    c->hb_last_ns = now_ns;
    c->hb_frames = frames_done;
    c->hb_flags = flags;
}

int core_add_detection(core_t *c, const spot_det_t *d, const core_tel_t *tel, int64_t now_ns)
{
    plan_det_t pd;

    if (!c->running || !tel->valid || c->tel_stale) return 0;
    pd.n_m = d->n_m;
    pd.e_m = d->e_m;
    pd.radius_m = d->radius_m;
    pd.conf = d->conf;
    pd.det_id = d->det_id;
    pd.cls = d->cls;
    return plan_add_detection(&c->plan, &pd, &tel->state, now_ns);
}

static void force_all(core_t *c, int cause, plan_out_t out[PLAN_BANKS])
{
    int bank;

    for (bank = 0; bank < PLAN_BANKS; bank++) plan_force_off(&c->plan, bank, cause, &out[bank]);
    c->blanket_on = 0;
}

void core_tick(core_t *c, const core_tel_t *tel, int64_t now_ns, plan_out_t out[PLAN_BANKS])
{
    const core_cfg_t *cfg = &c->cfg;
    double tel_age_s, hb_age_s, speed = 0.0;
    int bank, stale_now;

    c->ticks++;

    /* 1. telemetry freshness: stale at once, fresh again only after a few good samples */
    tel_age_s = tel->valid ? (double)(now_ns - tel->t_rx_ns) / NS_PER_S : 1e9;
    stale_now = tel_age_s > cfg->tel_timeout_s;
    if (stale_now) {
        c->tel_stale = 1;
        c->tel_fresh = 0;
    } else if (c->tel_stale) {
        if (tel->seq != c->tel_last_seq) c->tel_fresh++;
        if (c->tel_fresh >= cfg->tel_fresh_needed) c->tel_stale = 0;
    }
    c->tel_last_seq = tel->seq;
    if (tel->valid)
        speed = sqrt(tel->state.vn_mps * tel->state.vn_mps + tel->state.ve_mps * tel->state.ve_mps);

    /* 2. detector liveness */
    hb_age_s = c->hb_seen ? (double)(now_ns - c->hb_last_ns) / NS_PER_S : 1e9;
    c->det_stale = !c->hb_seen || hb_age_s > cfg->hb_timeout_s || !(c->hb_flags & 1u) ||
                   (double)(now_ns - c->frames_change_ns) / NS_PER_S > cfg->frames_stall_s;

    /* 3. decide the outputs */
    if (c->all_off_req || !c->running) {
        force_all(c, CAUSE_STOP, out);
        c->all_off_req = 0;
        c->failsafe = c->tel_stale ? FAILSAFE_TEL_STALE : FAILSAFE_NONE;
    } else if (c->tel_stale) {
        force_all(c, CAUSE_TEL_STALE, out);
        c->failsafe = FAILSAFE_TEL_STALE;
    } else if (c->det_stale && c->fallback == FALLBACK_BLANKET) {
        const int in_field = !cfg->blanket_bounded ||
                             (tel->state.n_m >= cfg->blanket_n_min_m &&
                              tel->state.n_m <= cfg->blanket_n_max_m);

        if (speed >= cfg->plan.v_min_mps && in_field) {
            for (bank = 0; bank < PLAN_BANKS; bank++) plan_blanket(&c->plan, bank, &out[bank]);
            c->blanket_on = 1;
        } else {
            force_all(c, in_field ? CAUSE_SLOW : CAUSE_BLANKET, out); /* too slow, or outside the field */
            c->blanket_on = 0;
        }
        c->failsafe = FAILSAFE_DET_STALE;
    } else {
        /* normal operation; with a silent detector and fallback "stop" the windows that
         * already exist are still finished, and no new ones arrive */
        for (bank = 0; bank < PLAN_BANKS; bank++)
            plan_step(&c->plan, bank, &tel->state, now_ns, &out[bank]);
        if (c->blanket_on) {
            /* leaving blanket: the closes above are the end of the fallback */
            for (bank = 0; bank < PLAN_BANKS; bank++)
                if (out[bank].clr_mask) out[bank].cause = CAUSE_BLANKET;
            c->blanket_on = 0;
        }
        c->failsafe = c->det_stale ? FAILSAFE_DET_STALE : FAILSAFE_NONE;
    }
    if (c->boom_down && c->failsafe != FAILSAFE_TEL_STALE) c->failsafe = FAILSAFE_BOOM_DOWN;

    /* 4. advisories and status values */
    c->advisory = 0;
    c->lookahead_need_m = plan_lookahead_need_m(&c->plan, speed);
    if (speed > cfg->v_max_mps) c->advisory |= ADVISORY_OVERSPEED;
    if (c->lookahead_need_m > cfg->visible_ahead_m) c->advisory |= ADVISORY_LOOKAHEAD_SHORT;
    c->v_mps = speed;
    c->tel_age_ms = tel_age_s > 1e6 ? 1e9 : tel_age_s * 1000.0;
    c->hb_age_ms = hb_age_s > 1e6 ? 1e9 : hb_age_s * 1000.0;

    /* 5. self-check of the safety invariant: no valve open on stale telemetry */
    if (stale_now && (c->plan.on_mask[0] | c->plan.on_mask[1] | c->plan.on_mask[2]))
        c->invariant_trips++;
}

void core_fill_status(const core_t *c, spot_status_t *st)
{
    st->ticks = c->ticks;
    st->windows_active = plan_windows_active(&c->plan, 0);
    st->windows_late = c->plan.windows_late;
    st->windows_missed = c->plan.windows_missed;
    st->tel_age_ms = (float)c->tel_age_ms;
    st->hb_age_ms = (float)c->hb_age_ms;
    st->v_mps = (float)c->v_mps;
    st->lookahead_need_m = (float)c->lookahead_need_m;
    st->failsafe = (uint8_t)c->failsafe;
    st->fallback = (uint8_t)c->fallback;
    st->advisory = (uint8_t)c->advisory;
    st->out0 = (uint8_t)(c->plan.on_mask[0] & 0xFFu);
}

uint32_t core_sizeof(void)
{
    return (uint32_t)sizeof(core_t);
}
