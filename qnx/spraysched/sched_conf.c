/* sched_conf.c - see sched_conf.h. Pure C11. */
#include "sched_conf.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

static int mode_from_name(const char *name)
{
    if (strcmp(name, "full") == 0) return PLAN_MODE_FULL;
    if (strcmp(name, "distance") == 0) return PLAN_MODE_DISTANCE;
    if (strcmp(name, "time") == 0) return PLAN_MODE_TIME;
    return -1;
}

int sched_conf_to_core(conf_t *conf, core_cfg_t *cfg, char *err, size_t err_size)
{
    plan_cfg_t *p = &cfg->plan;
    char name[16];
    int bank;

    memset(cfg, 0, sizeof(*cfg));

    p->n_nozzles = (int)conf_need_long(conf, "boom.n_nozzles");
    p->max_windows_per_nozzle = (int)conf_need_long(conf, "planner.max_windows_per_nozzle");
    for (bank = 0; bank < PLAN_BANKS; bank++) {
        if (conf_list_item(conf, "boom.banks", bank, name, sizeof(name)) != 0 ||
            (p->mode[bank] = mode_from_name(name)) < 0) {
            if (err) snprintf(err, err_size, "boom.banks: need %d of full,distance,time", PLAN_BANKS);
            return -1;
        }
    }
    p->spacing_m = conf_need_double(conf, "boom.spacing_m");
    p->band_m = conf_need_double(conf, "boom.band_m");
    p->x_boom_m = conf_need_double(conf, "boom.x_boom_m");
    p->tick_s = conf_need_double(conf, "planner.tick_ms") / 1000.0;
    p->lag_open_s = conf_need_double(conf, "planner.lag_open_s");
    p->lag_close_s = conf_need_double(conf, "planner.lag_close_s");
    p->drift_tau_s = conf_need_double(conf, "planner.drift_tau_s");
    p->margin_m = conf_need_double(conf, "planner.margin_m");
    p->gap_merge_m = conf_need_double(conf, "planner.gap_merge_m");
    p->v_nom_mps = conf_need_double(conf, "planner.v_nom_mps");
    p->v_min_mps = conf_need_double(conf, "planner.v_min_mps");
    p->min_on_s = conf_need_double(conf, "planner.min_on_s");
    p->min_off_s = conf_need_double(conf, "planner.min_off_s");
    p->heading_tol_deg = conf_need_double(conf, "planner.heading_tol_deg");
    p->heading_drop_s = conf_double(conf, "planner.heading_drop_s", 2.0);
    p->extrap_max_s = conf_need_double(conf, "planner.extrap_max_s");
    p->conf_min = conf_need_double(conf, "detector.conf_min");
    p->accel_gain = conf_double(conf, "planner.accel_gain", 0.0);

    cfg->tel_timeout_s = conf_need_double(conf, "planner.tel_timeout_ms") / 1000.0;
    cfg->hb_timeout_s = conf_need_double(conf, "planner.hb_timeout_ms") / 1000.0;
    cfg->frames_stall_s = conf_double(conf, "planner.frames_stall_s", 1.0);
    cfg->tel_fresh_needed = (int)conf_long(conf, "planner.tel_fresh_needed", 3);
    cfg->v_max_mps = conf_need_double(conf, "planner.v_max_mps");
    cfg->visible_ahead_m = conf_need_double(conf, "camera.visible_ahead_m");
    {
        const double lo = conf_double(conf, "planner.blanket_n_min_m", NAN);
        const double hi = conf_double(conf, "planner.blanket_n_max_m", NAN);

        if (isnan(lo) != isnan(hi) || lo >= hi) { /* a NaN compares false: unset passes */
            if (err) snprintf(err, err_size, "planner.blanket_n_min_m/max_m: need both, min < max");
            return -1;
        }
        cfg->blanket_bounded = !isnan(lo);
        cfg->blanket_n_min_m = cfg->blanket_bounded ? lo : 0.0;
        cfg->blanket_n_max_m = cfg->blanket_bounded ? hi : 0.0;
    }
    cfg->fallback = strcmp(conf_str(conf, "planner.fallback", "stop"), "blanket") == 0
                        ? FALLBACK_BLANKET : FALLBACK_STOP;

    if (conf->missing) {
        if (err) snprintf(err, err_size, "missing or malformed key: %s", conf->first_missing);
        return -1;
    }
    if (p->n_nozzles < 1 || p->n_nozzles > PLAN_MAX_NOZZLES ||
        p->max_windows_per_nozzle < 1 || p->max_windows_per_nozzle > PLAN_MAX_WINDOWS ||
        p->tick_s <= 0.0 || p->band_m <= 0.0 || p->v_min_mps <= 0.0) {
        if (err) snprintf(err, err_size, "value out of range (nozzles, windows, tick, band or v_min)");
        return -1;
    }
    return 0;
}

int sched_conf_from_text(const char *text, core_cfg_t *cfg, char *err, size_t err_size)
{
    static conf_t conf; /* large; not on the stack. Not reentrant, used at start-up only. */

    if (conf_load_text(&conf, text) != 0) {
        if (err) snprintf(err, err_size, "malformed line or table full");
        return -1;
    }
    return sched_conf_to_core(&conf, cfg, err, err_size);
}
