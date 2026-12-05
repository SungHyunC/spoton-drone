/* tel_parse.c - see tel_parse.h. */
#include "tel_parse.h"

#include <string.h>

/* The generated MAVLink headers are not warning-clean under -Wall -Wextra. */
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Waddress-of-packed-member"
#pragma GCC diagnostic ignored "-Wunused-parameter"
#pragma GCC diagnostic ignored "-Wsign-compare"
#pragma GCC diagnostic ignored "-Wcast-align"
#pragma GCC diagnostic ignored "-Wpedantic"
#include <common/mavlink.h>
#pragma GCC diagnostic pop

void tel_parser_init(tel_parser_t *p)
{
    memset(p, 0, sizeof(*p));
    p->px4_sysid = 1;
}

int tel_parser_feed(tel_parser_t *p, const uint8_t *buf, size_t len, tel_sample_t *out, int max_out)
{
    /* channel 0 of the library holds the framing state; the bridge has one MAVLink link */
    mavlink_message_t msg;
    mavlink_status_t status;
    int n = 0;
    size_t i;

    p->n_clock = 0;
    for (i = 0; i < len; i++) {
        if (!mavlink_parse_char(MAVLINK_COMM_0, buf[i], &msg, &status)) continue;
        switch (msg.msgid) {
        case MAVLINK_MSG_ID_HEARTBEAT:
            if (msg.compid == MAV_COMP_ID_AUTOPILOT1) p->px4_sysid = msg.sysid;
            p->n_heartbeat++;
            break;
        case MAVLINK_MSG_ID_ATTITUDE:
            p->yaw = mavlink_msg_attitude_get_yaw(&msg);
            p->have_yaw = 1;
            p->n_attitude++;
            break;
        case MAVLINK_MSG_ID_LOCAL_POSITION_NED:
            p->n_local_pos++;
            if (p->have_yaw && n < max_out) {
                mavlink_local_position_ned_t lp;

                mavlink_msg_local_position_ned_decode(&msg, &lp);
                out[n].time_boot_ms = lp.time_boot_ms;
                out[n].n = lp.x;
                out[n].e = lp.y;
                out[n].d = lp.z;
                out[n].vn = lp.vx;
                out[n].ve = lp.vy;
                out[n].vd = lp.vz;
                out[n].yaw = p->yaw;
                n++;
            }
            break;
        case MAVLINK_MSG_ID_TIMESYNC:
            if (msg.compid == MAV_COMP_ID_AUTOPILOT1) {
                mavlink_timesync_t ts;

                /* tc1 == 0: the autopilot's own stamp (ts1), not its answer to
                 * somebody else's request */
                mavlink_msg_timesync_decode(&msg, &ts);
                if (ts.tc1 == 0 && ts.ts1 > 0) {
                    p->n_timesync++;
                    if (p->n_clock < TEL_CLOCK_MAX) p->clock_ns[p->n_clock++] = ts.ts1;
                }
            }
            break;
        default:
            p->n_other++;
            break;
        }
    }
    return n;
}

size_t tel_pack_heartbeat(uint8_t *buf, uint8_t sysid, uint8_t compid)
{
    mavlink_message_t msg;

    mavlink_msg_heartbeat_pack(sysid, compid, &msg, MAV_TYPE_ONBOARD_CONTROLLER,
                               MAV_AUTOPILOT_INVALID, 0, 0, MAV_STATE_ACTIVE);
    return mavlink_msg_to_send_buffer(buf, &msg);
}

size_t tel_pack_rate_request(uint8_t *buf, uint8_t sysid, uint8_t compid, uint8_t target_sysid,
                             uint32_t msg_id, double hz)
{
    mavlink_message_t msg;
    float interval_us = hz > 0.0 ? (float)(1e6 / hz) : -1.0f;

    /* param1 message id, param2 interval in us; the rest must be 0 (docs/SPEC.md 4.1) */
    mavlink_msg_command_long_pack(sysid, compid, &msg, target_sysid, MAV_COMP_ID_AUTOPILOT1,
                                  MAV_CMD_SET_MESSAGE_INTERVAL, 0, (float)msg_id, interval_us,
                                  0.0f, 0.0f, 0.0f, 0.0f, 0.0f);
    return mavlink_msg_to_send_buffer(buf, &msg);
}
