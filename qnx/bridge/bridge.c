/*
 * bridge - all network I/O of the SpotOn guest (docs/SPEC.md section 4.1).
 *
 * Four threads, each with the scheduling its job deserves:
 *
 *   tel_rx  SCHED_FIFO sched.tel_prio. PX4 telemetry (MAVLink v2 over UDP) ->
 *           clock offset estimate (from PX4's TIMESYNC messages, clocksync.h) ->
 *           IPC_TEL to spraysched with MsgSend(). Also sends the 1 Hz heartbeat and
 *           the message-rate requests to PX4.
 *   det_rx  SCHED_SPORADIC (sched.det_sporadic). SPOT datagrams from the host
 *           (detections, heartbeat, commands) are validated and forwarded. A flood
 *           of detections can only use this thread's budget at its normal priority;
 *           after that it runs at the low priority, below everything that matters.
 *           spraysched's receive thread inherits the sender's priority, so the
 *           isolation carries across the message pass.
 *   out_tx  blocks in read() on /dev/boom/events and forwards valve edges to the
 *           host as SPOT EDGE, stamped with the PX4 time estimate.
 *   status  every 100 ms asks spraysched for its status and sends SPOT STATUS.
 *
 * If spraysched or the valve driver disappears the threads reconnect every 100 ms.
 * det_rx remembers the run the host started and repeats it to a restarted spraysched,
 * so spraying goes on with the next detections without any action from the host.
 *
 * Usage: bridge [-c spoton.conf] [-U uid:gid] [-D fifo:PRIO]
 *   -D fifo:PRIO  run det_rx as plain SCHED_FIFO at PRIO instead of sporadic
 *                 (design ablation E5; also the fallback if sporadic is refused)
 */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>
#include <sys/socket.h>
#include <sys/time.h>

#include "../common/boom_api.h"
#include "../common/clocksync.h"
#include "../common/conf.h"
#include "../common/qutil.h"
#include "../common/spoton_ipc.h"
#include "spot_rx.h"
#include "tel_parse.h"

#define PROG          "bridge"
#define RETRY_NS      100000000LL
#define STATUS_NS     100000000LL
#define HEARTBEAT_NS  1000000000LL
#define RATES_NS      5000000000LL

typedef struct {
    int      coid;
    int64_t  next_try_ns;
    unsigned opens;      /* successful name_open() calls: changes when spraysched came back */
} sched_conn_t;

/* ---- configuration (read once at start) ------------------------------------ */

static struct {
    struct sockaddr_in host_spot, host_mav;
    int    guest_mav_port, guest_spot_port;
    int    sysid, compid;
    double rate_local_pos_hz, rate_attitude_hz, rate_timesync_hz;
    int    tel_prio, out_prio;
    int    det_prio, det_low_prio, det_max_repl;
    double det_budget_ms, det_period_ms;
    int    det_force_fifo; /* 0 = sporadic, otherwise the FIFO priority to use */
} cfg;

/* ---- shared between threads -------------------------------------------------- */

static atomic_llong offset_ns;          /* QNX monotonic - PX4 boot time */
static atomic_uint  det_bad, run_id, sched_send_fail;
static int          out_sock = -1;      /* sendto() is used from two threads */

/* ---- spraysched connection (one per thread) ------------------------------------ */

static int sched_send(sched_conn_t *c, const void *msg, size_t len, void *reply, size_t rlen)
{
    int64_t now;

    if (c->coid < 0) {
        now = mono_ns();
        if (now < c->next_try_ns) return -1;
        c->coid = name_open(SPOTON_SCHED_NAME, 0);
        if (c->coid < 0) {
            c->next_try_ns = now + RETRY_NS;
            return -1;
        }
        c->opens++;
    }
    if (msg == NULL) return 0; /* connect only */
    if (MsgSend(c->coid, msg, len, reply, rlen) == -1) {
        /* an error reply to this one message keeps the connection; anything else
         * means the server is gone */
        if (errno != EINVAL && errno != EAGAIN && errno != ENOSYS && errno != EINTR) {
            name_close(c->coid);
            c->coid = -1;
            c->next_try_ns = mono_ns() + RETRY_NS;
        }
        atomic_fetch_add_explicit(&sched_send_fail, 1, memory_order_relaxed);
        return -1;
    }
    return 0;
}

static int udp_socket(int port, int timeout_ms)
{
    struct sockaddr_in addr;
    struct timeval tv;
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    int on = 1;

    if (fd < 0) return -1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &on, sizeof(on));
    if (timeout_ms > 0) {
        tv.tv_sec = timeout_ms / 1000;
        tv.tv_usec = (timeout_ms % 1000) * 1000;
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    }
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    addr.sin_port = htons((uint16_t)port);
    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) != 0) {
        close(fd);
        return -1;
    }
    return fd;
}

/* ---- tel_rx ---------------------------------------------------------------------- */

static void *tel_rx_thread(void *arg)
{
    static uint8_t buf[2048];
    uint8_t tx[TEL_TX_MAX];
    tel_sample_t samples[16];
    tel_parser_t parser;
    clocksync_t clock;
    sched_conn_t conn = { -1, 0, 0 };
    ipc_tel_t tel;
    int64_t next_hb = 0, next_rates = 0;
    int fd, i, synced = -1;

    (void)arg;
    pthread_setname_np(pthread_self(), "tel_rx");
    if ((fd = udp_socket(cfg.guest_mav_port, 100)) < 0) {
        logmsg(PROG, "tel_rx: UDP port %d: %s", cfg.guest_mav_port, strerror(errno));
        exit(EXIT_FAILURE);
    }
    tel_parser_init(&parser);
    clocksync_init(&clock, 0);

    for (;;) {
        ssize_t n = recv(fd, buf, sizeof(buf), 0);
        int64_t now = mono_ns();

        if (n > 0) {
            int k = tel_parser_feed(&parser, buf, (size_t)n, samples, 16);

            /* PX4 stamps a TIMESYNC message as it sends it: these carry the clock. */
            for (i = 0; i < parser.n_clock; i++) {
                int64_t off = clocksync_observe(&clock, now, parser.clock_ns[i], CLOCKSYNC_SENT);

                atomic_store_explicit(&offset_ns, off, memory_order_relaxed);
            }
            for (i = 0; i < k; i++) {
                const tel_sample_t *s = &samples[i];
                /* A position sample's stamp is the sample's own time; it only serves as
                 * a clock observation while there is no TIMESYNC (clocksync.h). */
                int64_t off = clocksync_observe(&clock, now, (int64_t)s->time_boot_ms * 1000000LL,
                                                CLOCKSYNC_SAMPLE);

                atomic_store_explicit(&offset_ns, off, memory_order_relaxed);
                memset(&tel, 0, sizeof(tel));
                tel.hdr.type = IPC_TEL;
                tel.t_sample_px4_us = (uint64_t)s->time_boot_ms * 1000ULL;
                tel.t_rx_qnx_ns = now;
                tel.offset_ns = off;
                tel.n = s->n;
                tel.e = s->e;
                tel.d = s->d;
                tel.vn = s->vn;
                tel.ve = s->ve;
                tel.vd = s->vd;
                tel.yaw = s->yaw;
                sched_send(&conn, &tel, sizeof(tel), NULL, 0);
            }
            if (clock.valid && clock.synced != synced) {
                synced = clock.synced;
                logmsg(PROG, "clock: %s", synced ? "aligned with PX4's TIMESYNC messages"
                       : "no TIMESYNC messages, aligned with the stamps of the position samples");
            }
        }
        if (now >= next_hb) {
            size_t len = tel_pack_heartbeat(tx, (uint8_t)cfg.sysid, (uint8_t)cfg.compid);

            sendto(fd, tx, len, 0, (struct sockaddr *)&cfg.host_mav, sizeof(cfg.host_mav));
            next_hb = now + HEARTBEAT_NS;
        }
        if (now >= next_rates) {
            /* PX4 changes the rate only on the link the request arrived on, so this is
             * repeated: it also covers a PX4 restart. */
            size_t len = tel_pack_rate_request(tx, (uint8_t)cfg.sysid, (uint8_t)cfg.compid,
                                               parser.px4_sysid, TEL_MSG_LOCAL_POSITION_NED,
                                               cfg.rate_local_pos_hz);

            sendto(fd, tx, len, 0, (struct sockaddr *)&cfg.host_mav, sizeof(cfg.host_mav));
            len = tel_pack_rate_request(tx, (uint8_t)cfg.sysid, (uint8_t)cfg.compid,
                                        parser.px4_sysid, TEL_MSG_ATTITUDE, cfg.rate_attitude_hz);
            sendto(fd, tx, len, 0, (struct sockaddr *)&cfg.host_mav, sizeof(cfg.host_mav));
            len = tel_pack_rate_request(tx, (uint8_t)cfg.sysid, (uint8_t)cfg.compid,
                                        parser.px4_sysid, TEL_MSG_TIMESYNC, cfg.rate_timesync_hz);
            sendto(fd, tx, len, 0, (struct sockaddr *)&cfg.host_mav, sizeof(cfg.host_mav));
            next_rates = now + RATES_NS;
        }
    }
    return NULL;
}

/* ---- det_rx ---------------------------------------------------------------------- */

/* The run state the host has set, kept so that it can be repeated to a restarted
 * scheduler (a new spraysched starts with no run and would ignore every detection). */
typedef struct {
    ipc_msg_t fallback, start;
    size_t    fallback_len, start_len; /* 0 = nothing to repeat */
} run_state_t;

static void run_state_note(run_state_t *rs, const ipc_msg_t *msg, size_t len)
{
    switch (msg->cmd.cmd.op) {
    case CMD_SET_FALLBACK:
        rs->fallback = *msg;
        rs->fallback_len = len;
        break;
    case CMD_START_RUN:
        rs->start = *msg;
        rs->start_len = len;
        break;
    case CMD_STOP_RUN:
    case CMD_ALL_OFF: /* an operator's "all off" must not be undone by a restart */
        rs->start_len = 0;
        break;
    default:
        break;
    }
}

static void *det_rx_thread(void *arg)
{
    static uint8_t buf[2048];
    static ipc_msg_t msg;
    static run_state_t rs;
    sched_conn_t conn = { -1, 0, 0 };
    unsigned opens_seen = 0;
    int fd;

    (void)arg;
    pthread_setname_np(pthread_self(), "det_rx");
    if ((fd = udp_socket(cfg.guest_spot_port, 0)) < 0) {
        logmsg(PROG, "det_rx: UDP port %d: %s", cfg.guest_spot_port, strerror(errno));
        exit(EXIT_FAILURE);
    }
    for (;;) {
        ssize_t n = recv(fd, buf, sizeof(buf), 0);
        size_t len = 0;
        int kind;

        if (n <= 0) continue;
        kind = spot_rx_parse(buf, (size_t)n, &msg, &len);
        if (kind == 0) {
            atomic_fetch_add_explicit(&det_bad, 1, memory_order_relaxed);
            continue;
        }
        if (kind == IPC_CMD && msg.cmd.cmd.op == CMD_START_RUN)
            atomic_store_explicit(&run_id, msg.cmd.cmd.arg32 ? msg.cmd.cmd.arg32 : msg.hdr.run_id,
                                  memory_order_relaxed);
        if (sched_send(&conn, NULL, 0, NULL, 0) == 0 && conn.opens != opens_seen) {
            /* first connection, or spraysched is back after a restart */
            if (opens_seen != 0 && rs.start_len != 0) {
                if (rs.fallback_len != 0) sched_send(&conn, &rs.fallback, rs.fallback_len, NULL, 0);
                sched_send(&conn, &rs.start, rs.start_len, NULL, 0);
                logmsg(PROG, "det_rx: scheduler is back, run repeated to it");
            }
            opens_seen = conn.opens;
        }
        if (kind == IPC_CMD) run_state_note(&rs, &msg, len);
        sched_send(&conn, &msg, len, NULL, 0);
    }
    return NULL;
}

/* ---- out_tx: valve edges to the host ----------------------------------------------- */

static void *out_tx_thread(void *arg)
{
    static boom_edge_t edges[SPOT_EDGE_MAX];
    static struct {
        spot_hdr_t        hdr;
        spot_edge_batch_t batch;
        spot_edge_t       edge[SPOT_EDGE_MAX];
    } __attribute__((packed)) pkt;
    struct timespec retry = { 0, RETRY_NS };
    uint32_t seq = 0;
    int fd = -1;

    (void)arg;
    pthread_setname_np(pthread_self(), "out_tx");
    for (;;) {
        ssize_t n;
        size_t count, i;
        int64_t off;

        if (fd < 0 && (fd = open(BOOM_PATH_EVENTS, O_RDONLY)) < 0) {
            nanosleep(&retry, NULL);
            continue;
        }
        n = read(fd, edges, sizeof(edges)); /* blocks until the driver has an edge */
        if (n < (ssize_t)sizeof(boom_edge_t)) {
            if (n < 0 && errno == EINTR) continue;
            close(fd); /* the driver went away: reopen when it is back */
            fd = -1;
            nanosleep(&retry, NULL);
            continue;
        }
        count = (size_t)n / sizeof(boom_edge_t);
        off = atomic_load_explicit(&offset_ns, memory_order_relaxed);
        spot_tx_header(&pkt.hdr, SPOT_EDGE, ++seq,
                       atomic_load_explicit(&run_id, memory_order_relaxed));
        pkt.batch.count = (uint16_t)count;
        pkt.batch.pad = 0;
        for (i = 0; i < count; i++) {
            pkt.edge[i].qnx_ns = edges[i].qnx_ns;
            pkt.edge[i].px4_us_est = (uint64_t)(((int64_t)edges[i].qnx_ns - off) / 1000);
            pkt.edge[i].window_id = edges[i].window_id;
            pkt.edge[i].planned_s_m = edges[i].planned_s_m;
            pkt.edge[i].u_n = edges[i].u_n;
            pkt.edge[i].u_e = edges[i].u_e;
            pkt.edge[i].bank = edges[i].bank;
            pkt.edge[i].nozzle = edges[i].nozzle;
            pkt.edge[i].state = edges[i].state;
            pkt.edge[i].cause = edges[i].cause;
        }
        sendto(out_sock, &pkt, sizeof(pkt.hdr) + sizeof(pkt.batch) + count * sizeof(spot_edge_t), 0,
               (struct sockaddr *)&cfg.host_spot, sizeof(cfg.host_spot));
    }
    return NULL;
}

/* ---- status ---------------------------------------------------------------------- */

static void *status_thread(void *arg)
{
    static struct {
        spot_hdr_t    hdr;
        spot_status_t st;
    } __attribute__((packed)) pkt;
    sched_conn_t conn = { -1, 0, 0 };
    ipc_get_status_t req;
    struct timespec next;
    uint32_t seq = 0;

    (void)arg;
    pthread_setname_np(pthread_self(), "status");
    clock_gettime(CLOCK_MONOTONIC, &next);
    for (;;) {
        next.tv_nsec += STATUS_NS;
        if (next.tv_nsec >= 1000000000L) {
            next.tv_nsec -= 1000000000L;
            next.tv_sec++;
        }
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);

        memset(&req, 0, sizeof(req));
        req.hdr.type = IPC_GET_STATUS;
        if (sched_send(&conn, &req, sizeof(req), &pkt.st, sizeof(pkt.st)) != 0) continue;
        pkt.st.det_bad = atomic_load_explicit(&det_bad, memory_order_relaxed);
        spot_tx_header(&pkt.hdr, SPOT_STATUS, ++seq,
                       atomic_load_explicit(&run_id, memory_order_relaxed));
        sendto(out_sock, &pkt, sizeof(pkt), 0, (struct sockaddr *)&cfg.host_spot,
               sizeof(cfg.host_spot));
    }
    return NULL;
}

/* ---- start-up ---------------------------------------------------------------------- */

static int host_addr(struct sockaddr_in *addr, const char *ip, long port)
{
    memset(addr, 0, sizeof(*addr));
    addr->sin_family = AF_INET;
    addr->sin_port = htons((uint16_t)port);
    return inet_pton(AF_INET, ip, &addr->sin_addr) == 1 ? 0 : -1;
}

static void ms_to_timespec(double ms, struct timespec *ts)
{
    ts->tv_sec = (time_t)(ms / 1000.0);
    ts->tv_nsec = (long)((ms - (double)ts->tv_sec * 1000.0) * 1e6);
}

/* det_rx as a sporadic thread; returns 0 or an errno value. */
static int start_det_sporadic(pthread_t *th)
{
    pthread_attr_t attr;
    struct sched_param sp;
    int rc;

    memset(&sp, 0, sizeof(sp));
    sp.sched_priority = cfg.det_prio;
    sp.sched_ss_low_priority = cfg.det_low_prio;
    sp.sched_ss_max_repl = cfg.det_max_repl;
    ms_to_timespec(cfg.det_period_ms, &sp.sched_ss_repl_period);
    ms_to_timespec(cfg.det_budget_ms, &sp.sched_ss_init_budget);

    if ((rc = pthread_attr_init(&attr)) != 0) return rc;
    if ((rc = pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED)) != 0) return rc;
    if ((rc = pthread_attr_setschedpolicy(&attr, SCHED_SPORADIC)) != 0) return rc;
    if ((rc = pthread_attr_setschedparam(&attr, &sp)) != 0) return rc;
    return pthread_create(th, &attr, det_rx_thread, NULL);
}

static int start_fifo(pthread_t *th, int prio, void *(*fn)(void *))
{
    pthread_attr_t attr;
    int rc = fifo_attr(&attr, prio);

    return rc != 0 ? rc : pthread_create(th, &attr, fn, NULL);
}

int main(int argc, char *argv[])
{
    static conf_t conf;
    const char *conf_path = SPOTON_CONF_DEFAULT;
    pthread_t th;
    uid_t uid = 0;
    gid_t gid = 0;
    int drop = 0, opt, rc;
    const int no_abilities[] = { -1 };

    while ((opt = getopt(argc, argv, "c:U:D:")) != -1) {
        switch (opt) {
        case 'c':
            conf_path = optarg;
            break;
        case 'U':
            if (parse_ids(optarg, &uid, &gid) != 0) {
                logmsg(PROG, "-U needs uid:gid");
                return EXIT_FAILURE;
            }
            drop = 1;
            break;
        case 'D':
            if (strncmp(optarg, "fifo:", 5) != 0 || (cfg.det_force_fifo = atoi(optarg + 5)) < 1) {
                logmsg(PROG, "-D needs fifo:PRIO");
                return EXIT_FAILURE;
            }
            break;
        default:
            fprintf(stderr, "usage: bridge [-c spoton.conf] [-U uid:gid] [-D fifo:PRIO]\n");
            return EXIT_FAILURE;
        }
    }
    /* Nothing here needs root: give it up before the first socket is opened. */
    if (drop && drop_privileges(uid, gid, no_abilities) != 0) {
        logmsg(PROG, "cannot drop privileges: %s", strerror(errno));
        return EXIT_FAILURE;
    }

    if (conf_load_file(&conf, conf_path) != 0) {
        logmsg(PROG, "cannot read %s", conf_path);
        return EXIT_FAILURE;
    }
    if (host_addr(&cfg.host_spot, conf_str(&conf, "network.host_ip", ""),
                  conf_long(&conf, "network.host_spot_port", 15000)) != 0 ||
        host_addr(&cfg.host_mav, conf_str(&conf, "network.host_ip", ""),
                  conf_long(&conf, "network.relay_port", 14550)) != 0) {
        logmsg(PROG, "network.host_ip is not an IPv4 address");
        return EXIT_FAILURE;
    }
    cfg.guest_mav_port = (int)conf_long(&conf, "network.guest_mav_port", 14550);
    cfg.guest_spot_port = (int)conf_long(&conf, "network.guest_spot_port", 15100);
    cfg.sysid = (int)conf_long(&conf, "network.mav_sysid", 1);
    cfg.compid = (int)conf_long(&conf, "network.mav_compid", 191);
    cfg.rate_local_pos_hz = conf_double(&conf, "px4.rates_hz.LOCAL_POSITION_NED", 100.0);
    cfg.rate_attitude_hz = conf_double(&conf, "px4.rates_hz.ATTITUDE", 50.0);
    cfg.rate_timesync_hz = conf_double(&conf, "px4.rates_hz.TIMESYNC", 20.0);
    cfg.tel_prio = (int)conf_long(&conf, "sched.tel_prio", 50);
    cfg.out_prio = (int)conf_long(&conf, "sched.out_prio", 20);
    cfg.det_prio = (int)conf_long(&conf, "sched.det_sporadic.prio", 30);
    cfg.det_low_prio = (int)conf_long(&conf, "sched.det_sporadic.low_prio", 10);
    cfg.det_budget_ms = conf_double(&conf, "sched.det_sporadic.budget_ms", 2.0);
    cfg.det_period_ms = conf_double(&conf, "sched.det_sporadic.period_ms", 20.0);
    cfg.det_max_repl = (int)conf_long(&conf, "sched.det_sporadic.max_repl", 8);

    if ((out_sock = socket(AF_INET, SOCK_DGRAM, 0)) < 0) {
        logmsg(PROG, "socket: %s", strerror(errno));
        return EXIT_FAILURE;
    }

    if ((rc = start_fifo(&th, cfg.tel_prio, tel_rx_thread)) != 0) {
        logmsg(PROG, "tel_rx thread at priority %d: %s", cfg.tel_prio, strerror(rc));
        return EXIT_FAILURE;
    }
    if (cfg.det_force_fifo) {
        rc = start_fifo(&th, cfg.det_force_fifo, det_rx_thread);
        logmsg(PROG, "det_rx: SCHED_FIFO %d (requested with -D)", cfg.det_force_fifo);
    } else if ((rc = start_det_sporadic(&th)) == 0) {
        logmsg(PROG, "det_rx: SCHED_SPORADIC %d/%d, budget %.1f ms per %.1f ms", cfg.det_prio,
               cfg.det_low_prio, cfg.det_budget_ms, cfg.det_period_ms);
    } else {
        logmsg(PROG, "det_rx: sporadic scheduling refused (%s), using SCHED_FIFO %d",
               strerror(rc), cfg.det_low_prio);
        rc = start_fifo(&th, cfg.det_low_prio, det_rx_thread);
    }
    if (rc != 0) {
        logmsg(PROG, "det_rx thread: %s", strerror(rc));
        return EXIT_FAILURE;
    }
    if ((rc = start_fifo(&th, cfg.out_prio, out_tx_thread)) != 0 ||
        (rc = start_fifo(&th, cfg.out_prio, status_thread)) != 0) {
        logmsg(PROG, "output threads at priority %d: %s", cfg.out_prio, strerror(rc));
        return EXIT_FAILURE;
    }
    logmsg(PROG, "ready: telemetry :%d, SPOT :%d, host %s, uid %d gid %d", cfg.guest_mav_port,
           cfg.guest_spot_port, conf_str(&conf, "network.host_ip", "?"), (int)getuid(),
           (int)getgid());

    for (;;) pause();
}
