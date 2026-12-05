/*
 * spoton_ipc.h - QNX message-passing interface of spraysched ("spoton/sched").
 *
 * bridge sends these with MsgSend(); spraysched replies with an empty message,
 * except IPC_GET_STATUS, which is answered with a spot_status_t.
 */
#ifndef SPOTON_IPC_H
#define SPOTON_IPC_H

#include <stdint.h>

#ifdef __QNXNTO__
#include <sys/iomsg.h>
#include <sys/neutrino.h>
#else
/* Host builds (unit tests of the pure C parts) only need the message layouts. */
#define _IO_MAX 0x1FF
struct _pulse {
    uint16_t type, subtype;
    int8_t   code;
    uint8_t  zero[3];
    union { int sival_int; void *sival_ptr; } value;
    int32_t  scoid;
};
#endif

#include "spoton_proto.h"

#define SPOTON_SCHED_NAME "spoton/sched"

enum {
    IPC_TEL = _IO_MAX + 1,
    IPC_DET,
    IPC_HB,
    IPC_CMD,
    IPC_GET_STATUS
};

typedef struct {
    uint16_t type; /* IPC_* ; first field so it overlays the system message type */
    uint16_t count; /* IPC_DET: number of detections */
    uint32_t run_id;
} ipc_hdr_t;

typedef struct {
    ipc_hdr_t hdr;
    uint64_t  t_sample_px4_us;
    int64_t   t_rx_qnx_ns;
    int64_t   offset_ns; /* QNX monotonic minus PX4 boot time */
    float     n, e, d, vn, ve, vd, yaw;
} ipc_tel_t;

typedef struct {
    ipc_hdr_t        hdr;
    spot_det_batch_t batch;
    spot_det_t       det[SPOT_DET_MAX];
} ipc_det_t;

typedef struct {
    ipc_hdr_t hdr;
    spot_hb_t hb;
} ipc_hb_t;

typedef struct {
    ipc_hdr_t  hdr;
    spot_cmd_t cmd;
} ipc_cmd_t;

typedef struct {
    ipc_hdr_t hdr;
} ipc_get_status_t;

typedef union {
    uint16_t         type;
    struct _pulse    pulse;
    ipc_hdr_t        hdr;
    ipc_tel_t        tel;
    ipc_det_t        det;
    ipc_hb_t         hb;
    ipc_cmd_t        cmd;
    ipc_get_status_t get_status;
} ipc_msg_t;

#endif /* SPOTON_IPC_H */
