/*
 * spot_rx.h - validate a SPOT datagram from the host and turn it into the IPC
 * message that is sent to spraysched. Pure C11, unit-tested on the host.
 */
#ifndef SPOTON_SPOT_RX_H
#define SPOTON_SPOT_RX_H

#include <stddef.h>
#include <stdint.h>

#include "../common/spoton_ipc.h"

/*
 * Returns the IPC type (IPC_DET, IPC_HB or IPC_CMD) and fills msg and msg_len, or 0
 * if the datagram must be dropped: wrong magic, version, type or length, more than
 * SPOT_DET_MAX detections, or a detection that is not a finite number.
 */
int spot_rx_parse(const uint8_t *buf, size_t len, ipc_msg_t *msg, size_t *msg_len);

/* Header for a datagram sent to the host. */
void spot_tx_header(spot_hdr_t *hdr, uint16_t type, uint32_t seq, uint32_t run_id);

#endif /* SPOTON_SPOT_RX_H */
