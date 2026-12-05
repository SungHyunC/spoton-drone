/* spot_rx.c - see spot_rx.h. Pure C11. */
#include "spot_rx.h"

#include <math.h>
#include <string.h>

int spot_rx_parse(const uint8_t *buf, size_t len, ipc_msg_t *msg, size_t *msg_len)
{
    spot_hdr_t hdr;
    const uint8_t *body = buf + sizeof(hdr);
    size_t body_len;

    if (len < sizeof(hdr)) return 0;
    memcpy(&hdr, buf, sizeof(hdr));
    if (hdr.magic != SPOT_MAGIC || hdr.version != SPOT_VERSION) return 0;
    body_len = len - sizeof(hdr);

    memset(&msg->hdr, 0, sizeof(msg->hdr));
    msg->hdr.run_id = hdr.run_id;

    switch (hdr.type) {
    case SPOT_DET: {
        spot_det_batch_t batch;
        unsigned i;

        if (body_len < sizeof(batch)) return 0;
        memcpy(&batch, body, sizeof(batch));
        if (batch.count > SPOT_DET_MAX) return 0;
        if (body_len != sizeof(batch) + (size_t)batch.count * sizeof(spot_det_t)) return 0;
        msg->det.batch = batch;
        memcpy(msg->det.det, body + sizeof(batch), (size_t)batch.count * sizeof(spot_det_t));
        for (i = 0; i < batch.count; i++) {
            const spot_det_t *d = &msg->det.det[i];

            if (!isfinite(d->n_m) || !isfinite(d->e_m) || !isfinite(d->radius_m) ||
                !isfinite(d->conf) || d->radius_m < 0.0f)
                return 0;
        }
        msg->hdr.type = IPC_DET;
        msg->hdr.count = batch.count;
        *msg_len = sizeof(ipc_hdr_t) + sizeof(batch) + (size_t)batch.count * sizeof(spot_det_t);
        return IPC_DET;
    }
    case SPOT_HB:
        if (body_len != sizeof(spot_hb_t)) return 0;
        memcpy(&msg->hb.hb, body, sizeof(spot_hb_t));
        msg->hdr.type = IPC_HB;
        *msg_len = sizeof(ipc_hb_t);
        return IPC_HB;
    case SPOT_CMD:
        if (body_len != sizeof(spot_cmd_t)) return 0;
        memcpy(&msg->cmd.cmd, body, sizeof(spot_cmd_t));
        if (msg->cmd.cmd.op < CMD_START_RUN || msg->cmd.cmd.op > CMD_ALL_OFF) return 0;
        msg->hdr.type = IPC_CMD;
        *msg_len = sizeof(ipc_cmd_t);
        return IPC_CMD;
    default:
        return 0;
    }
}

void spot_tx_header(spot_hdr_t *hdr, uint16_t type, uint32_t seq, uint32_t run_id)
{
    hdr->magic = SPOT_MAGIC;
    hdr->version = SPOT_VERSION;
    hdr->type = type;
    hdr->seq = seq;
    hdr->run_id = run_id;
}
