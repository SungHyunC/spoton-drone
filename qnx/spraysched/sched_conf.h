/*
 * sched_conf.h - build the executor configuration from spoton.conf.
 *
 * Pure C11. The host reference scheduler (host/spoton/refsched.py) calls the same
 * function through libspotplan.so, so the guest and the host tests cannot drift.
 */
#ifndef SPOTON_SCHED_CONF_H
#define SPOTON_SCHED_CONF_H

#include "../common/conf.h"
#include "core.h"

/*
 * Returns 0 on success. On error returns -1 and, if err is not NULL, writes a short
 * message (for example the first missing key) into it.
 */
int sched_conf_to_core(conf_t *conf, core_cfg_t *cfg, char *err, size_t err_size);

/* Convenience for language bindings: parse conf text and fill cfg. */
int sched_conf_from_text(const char *text, core_cfg_t *cfg, char *err, size_t err_size);

#endif /* SPOTON_SCHED_CONF_H */
