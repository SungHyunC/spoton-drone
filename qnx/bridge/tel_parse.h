/*
 * tel_parse.h - the MAVLink side of the bridge: parse PX4 telemetry datagrams and
 * build the two messages the bridge sends back (heartbeat, message-rate request).
 *
 * Uses the MAVLink C library v2 (common dialect, header only, MIT licensed
 * generated code; fetched by scripts/fetch_mavlink.sh). No OS calls, so it is
 * unit-tested on the host against pymavlink (tests/test_guest_c.py).
 */
#ifndef SPOTON_TEL_PARSE_H
#define SPOTON_TEL_PARSE_H

#include <stddef.h>
#include <stdint.h>

#define TEL_MSG_ATTITUDE           30
#define TEL_MSG_LOCAL_POSITION_NED 32
#define TEL_MSG_TIMESYNC           111
#define TEL_TX_MAX                 64 /* enough for any message built here */
#define TEL_CLOCK_MAX              4  /* TIMESYNC stamps kept from one datagram */

typedef struct {
    uint32_t time_boot_ms;
    float    n, e, d, vn, ve, vd;
    float    yaw; /* from the latest ATTITUDE */
} tel_sample_t;

typedef struct {
    float    yaw;
    int      have_yaw;
    uint8_t  px4_sysid;      /* learned from the autopilot heartbeat, default 1 */
    uint32_t n_heartbeat, n_attitude, n_local_pos, n_other, n_timesync;
    /* The autopilot's clock (ns since its boot) in the TIMESYNC messages of the last
     * datagram fed: it writes that stamp as it sends the message. */
    int      n_clock;
    int64_t  clock_ns[TEL_CLOCK_MAX];
} tel_parser_t;

void tel_parser_init(tel_parser_t *p);

/*
 * Feed one datagram. LOCAL_POSITION_NED messages (once a yaw is known) are written
 * to out[]; returns how many (at most max_out). p->clock_ns[0 .. p->n_clock) holds the
 * TIMESYNC stamps of this datagram.
 */
int tel_parser_feed(tel_parser_t *p, const uint8_t *buf, size_t len, tel_sample_t *out, int max_out);

/* Both return the number of bytes written to buf (at least TEL_TX_MAX bytes long). */
size_t tel_pack_heartbeat(uint8_t *buf, uint8_t sysid, uint8_t compid);
size_t tel_pack_rate_request(uint8_t *buf, uint8_t sysid, uint8_t compid, uint8_t target_sysid,
                             uint32_t msg_id, double hz);

#endif /* SPOTON_TEL_PARSE_H */
