/*
 * boom_api.h - devctl API and edge record of the /dev/boom resource manager.
 *
 * QNX only (uses <devctl.h>). Clients open /dev/boom/ctl and issue the devctls
 * below; /dev/boom/events streams boom_edge_t records.
 */
#ifndef SPOTON_BOOM_API_H
#define SPOTON_BOOM_API_H

#include <stdint.h>
#include <devctl.h>

#define BOOM_PATH_DIR    "/dev/boom"
#define BOOM_PATH_CTL    "/dev/boom/ctl"
#define BOOM_PATH_EVENTS "/dev/boom/events"
#define BOOM_SHM_NAME    "/spoton_boom_hw"

#define BOOM_MAX_BANKS   3
#define BOOM_MAX_NOZZLES 8
#define BOOM_EDGE_RING   4096 /* records kept for readers; oldest are overwritten */

typedef struct {
    uint32_t window_id;
    float    planned_s_m, u_n, u_e;
} boom_tag_t;

typedef struct {
    uint8_t    bank, cause;
    uint16_t   reserved;
    uint32_t   set_mask, clr_mask;     /* bits to turn on / off */
    boom_tag_t tag[BOOM_MAX_NOZZLES];  /* copied into the edge records */
} boom_set_t;

typedef struct {
    uint32_t out[BOOM_MAX_BANKS];
    uint32_t edges_total, edge_overruns, watchdog_trips, restarts;
} boom_state_t;

#define BOOM_DEVCTL_SET       __DIOT(_DCMD_MISC, 0x01, boom_set_t)
#define BOOM_DEVCTL_KEEPALIVE __DION(_DCMD_MISC, 0x02)
#define BOOM_DEVCTL_ALL_OFF   __DIOT(_DCMD_MISC, 0x03, uint32_t) /* cause */
#define BOOM_DEVCTL_GET       __DIOF(_DCMD_MISC, 0x04, boom_state_t)

/*
 * One valve edge. state: 1 = opened, 0 = closed. cause: CAUSE_* in spoton_proto.h.
 * For edges written by the watchdog (CAUSE_WATCHDOG) planned_s_m is reused: it holds
 * the time in milliseconds since the last SET or KEEPALIVE.
 */
typedef struct {
    uint64_t qnx_ns; /* CLOCK_MONOTONIC right after the register write */
    uint32_t window_id;
    float    planned_s_m, u_n, u_e;
    uint8_t  bank, nozzle, state, cause;
} boom_edge_t;

/* The "hardware": output registers that survive a driver restart. */
typedef struct {
    uint32_t out[BOOM_MAX_BANKS];
    uint32_t restarts; /* how many times a driver has attached */
} boom_hw_t;

#endif /* SPOTON_BOOM_API_H */
