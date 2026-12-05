/*
 * spoton_proto.h - SPOT wire protocol shared by the QNX guest and the host.
 *
 * Little-endian, packed. Keep in sync with host/spoton/proto.py; the sizes are
 * checked by tests/test_proto.py against tests/proto_sizes.c.
 *
 * Pure C11, no OS headers: this file is also compiled with the host gcc.
 */
#ifndef SPOTON_PROTO_H
#define SPOTON_PROTO_H

#include <stdint.h>

#define SPOT_MAGIC   0x544F5053u /* "SPOT" as little-endian bytes */
#define SPOT_VERSION 1

enum { SPOT_DET = 1, SPOT_HB = 2, SPOT_CMD = 3, SPOT_EDGE = 4, SPOT_STATUS = 5 };

#define SPOT_DET_MAX  32 /* detections per DET datagram */
#define SPOT_EDGE_MAX 32 /* edges per EDGE datagram */

#define SPOT_CLS_WEED 1
#define SPOT_CLS_CROP 2

#pragma pack(push, 1)

typedef struct {
    uint32_t magic;
    uint16_t version, type;
    uint32_t seq, run_id;
} spot_hdr_t; /* 16 B */

/* DET = hdr + batch + count * det */
typedef struct {
    uint64_t capture_px4_us;
    uint32_t frame_id;
    uint16_t count, flags;
} spot_det_batch_t; /* 16 B */

typedef struct {
    float    n_m, e_m, radius_m, conf;
    uint32_t det_id;
    uint16_t cls, reserved; /* cls: SPOT_CLS_* */
} spot_det_t; /* 24 B */

typedef struct {
    uint64_t host_ns;
    uint32_t frames_done, flags; /* flags bit0: detector ok */
} spot_hb_t; /* 16 B */

typedef struct {
    uint16_t op, arg16;
    uint32_t arg32;
    float    argf;
} spot_cmd_t; /* 12 B */

enum { CMD_START_RUN = 1, CMD_STOP_RUN = 2, CMD_SET_FALLBACK = 3, CMD_ALL_OFF = 4 };
enum { FALLBACK_STOP = 0, FALLBACK_BLANKET = 1 }; /* arg16 of CMD_SET_FALLBACK */

/* EDGE = hdr + edge_batch + count * edge */
typedef struct {
    uint16_t count, pad;
} spot_edge_batch_t; /* 4 B */

typedef struct {
    uint64_t qnx_ns, px4_us_est;
    uint32_t window_id;
    float    planned_s_m, u_n, u_e;
    uint8_t  bank, nozzle, state, cause;
} spot_edge_t; /* 36 B */

enum {
    CAUSE_PLAN = 0, CAUSE_TEL_STALE = 1, CAUSE_DET_STALE = 2, CAUSE_WATCHDOG = 3,
    CAUSE_MANUAL = 4, CAUSE_RESTART = 5, CAUSE_BLANKET = 6, CAUSE_STOP = 7, CAUSE_SLOW = 8,
    CAUSE_CTRL_GONE = 9
};

enum { FAILSAFE_NONE = 0, FAILSAFE_TEL_STALE = 1, FAILSAFE_DET_STALE = 2, FAILSAFE_BOOM_DOWN = 3 };

#define ADVISORY_OVERSPEED       0x01u
#define ADVISORY_LOOKAHEAD_SHORT 0x02u

typedef struct {
    uint64_t qnx_ns;
    int64_t  offset_ns;
    uint32_t ticks, overruns, tel_rx, det_rx, det_bad, det_dropped;
    uint32_t windows_active, windows_late, windows_missed, boom_restarts, boom_down_ms;
    float    tel_age_ms, hb_age_ms, v_mps, lookahead_need_m;
    uint8_t  failsafe; /* FAILSAFE_* */
    uint8_t  fallback; /* FALLBACK_* */
    uint8_t  advisory; /* ADVISORY_* bits */
    uint8_t  out0;     /* bank 0 output mask (low 8 nozzles), for the safety invariant check */
} spot_status_t; /* 80 B */

#pragma pack(pop)

_Static_assert(sizeof(spot_hdr_t) == 16, "spot_hdr_t size");
_Static_assert(sizeof(spot_det_batch_t) == 16, "spot_det_batch_t size");
_Static_assert(sizeof(spot_det_t) == 24, "spot_det_t size");
_Static_assert(sizeof(spot_hb_t) == 16, "spot_hb_t size");
_Static_assert(sizeof(spot_cmd_t) == 12, "spot_cmd_t size");
_Static_assert(sizeof(spot_edge_batch_t) == 4, "spot_edge_batch_t size");
_Static_assert(sizeof(spot_edge_t) == 36, "spot_edge_t size");
_Static_assert(sizeof(spot_status_t) == 80, "spot_status_t size");

#endif /* SPOTON_PROTO_H */
