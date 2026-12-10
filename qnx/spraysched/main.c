/*
 * spraysched - the SpotOn spray scheduler (docs/SPEC.md section 4.2).
 *
 * Two threads:
 *
 *   rx    serves the "spoton/sched" channel (name_attach). The bridge sends
 *         telemetry, detections, heartbeats and commands with MsgSend(); while it
 *         handles a message this thread runs at the sender's priority (QNX message
 *         passing), so telemetry is handled ahead of detections without any code
 *         here. It never touches the plan: telemetry goes into a seqlock snapshot,
 *         everything else into lock-free rings.
 *
 *   exec  SCHED_FIFO, driven by a periodic pulse timer (planner.tick_ms). It owns
 *         all planning state, so there are no locks. Each tick it takes the newest
 *         telemetry, feeds queued detections to the planner, runs the safety rules
 *         (core.c) and applies the result to the valve driver with devctl().
 *         No allocation, no logging and no unbounded blocking on this path: the
 *         devctl has a kernel timeout.
 *
 * The decisions themselves are in plan.c and core.c, which are plain C and are unit
 * tested on the host. This file adds what only QNX provides: the channel, the
 * timer, the priorities and the driver calls.
 *
 * Usage: spraysched [-c spoton.conf] [-U uid:gid] [-p exec_priority]
 *   -p  override sched.exec_prio (used only by the design ablation E4)
 */
#include <devctl.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/dispatch.h>
#include <sys/iomsg.h>
#include <sys/neutrino.h>

#include "../common/boom_api.h"
#include "../common/conf.h"
#include "../common/lockfree.h"
#include "../common/qutil.h"
#include "../common/spoton_ipc.h"
#include "core.h"
#include "sched_conf.h"

/* QNX 8.0: receive ids are 64-bit (rcvid_t). Older SDKs used int. */
#ifndef __RCVID_T_SIZE
typedef int rcvid_t;
#endif

#define PROG             "spraysched"
#define DET_RING         1024
#define CTL_RING         64
#define DET_PER_TICK     64             /* bounds the work of one tick */
#define PULSE_TICK       (_PULSE_CODE_MINAVAIL + 1)
#define BOOM_RETRY_NS    10000000LL     /* reopen the valve driver every 10 ms */
#define BOOM_TIMEOUT_NS  5000000ULL     /* longest the executor waits for the driver */

enum { CTL_CMD = 1, CTL_HB = 2 };

typedef struct {
    uint8_t    kind;
    uint32_t   run_id;
    spot_cmd_t cmd;
    spot_hb_t  hb;
} ctl_item_t;

/* ---- shared between rx and exec (lock-free) -------------------------------- */

static seqlock_t   tel_lock;
static core_tel_t  tel_shared;
static seqlock_t   status_lock;
static spot_status_t status_shared;

static spsc_t      det_ring, ctl_ring;
static spot_det_t  det_buf[DET_RING];
static ctl_item_t  ctl_buf[CTL_RING];

static atomic_uint       tel_rx, det_rx, det_dropped;
static atomic_llong      offset_ns;

/* ---- exec-thread state ------------------------------------------------------- */

static core_t   core;
static int64_t  tick_ns;
static int      exec_prio;
static int      boom_fd = -1;
static int64_t  boom_next_try_ns;
static uint32_t overruns, boom_restarts;
static uint64_t boom_down_ns;

static int boom_call(int dcmd, void *data, size_t size)
{
    uint64_t timeout = BOOM_TIMEOUT_NS;

    /* If the driver neither accepts nor answers in time, the call fails with
     * ETIMEDOUT instead of holding up the executor. */
    TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, NULL, &timeout, NULL);
    return devctl(boom_fd, dcmd, data, size, NULL);
}

static void boom_lost(int64_t now)
{
    if (boom_fd >= 0) close(boom_fd);
    boom_fd = -1;
    boom_next_try_ns = now + BOOM_RETRY_NS;
    core_set_boom_down(&core, 1);
}

/*
 * A new connection to the driver: make its outputs equal to what the plan wants.
 *
 * Everything is closed first. A restarted driver has done that already, but a
 * restarted scheduler has an empty plan and may find valves that its predecessor
 * opened. The executor only sends changes, so it would never close them, and its
 * keep-alives would stop the driver's watchdog from doing it.
 */
static int boom_sync(void)
{
    uint32_t cause = CAUSE_RESTART;
    int bank;

    if (boom_call(BOOM_DEVCTL_ALL_OFF, &cause, sizeof(cause)) != EOK) return -1;
    for (bank = 0; bank < PLAN_BANKS; bank++) {
        boom_set_t set;

        if (core.plan.on_mask[bank] == 0) continue;
        memset(&set, 0, sizeof(set));
        set.bank = (uint8_t)bank;
        set.cause = CAUSE_RESTART;
        set.set_mask = core.plan.on_mask[bank];
        if (boom_call(BOOM_DEVCTL_SET, &set, sizeof(set)) != EOK) return -1;
    }
    return 0;
}

/* The driver is back: restore what the plan wants. */
static void boom_reopen(int64_t now)
{
    if (now < boom_next_try_ns) return;
    boom_fd = open(BOOM_PATH_CTL, O_RDWR);
    if (boom_fd < 0) {
        boom_next_try_ns = now + BOOM_RETRY_NS;
        return;
    }
    boom_restarts++;
    if (boom_sync() != 0) {
        boom_lost(now);
        return;
    }
    core_set_boom_down(&core, 0);
}

static void boom_apply(const plan_out_t out[PLAN_BANKS], int64_t now)
{
    int bank, sent = 0, nz;

    if (boom_fd < 0) {
        boom_down_ns += (uint64_t)tick_ns;
        boom_reopen(now);
        return;
    }
    for (bank = 0; bank < PLAN_BANKS; bank++) {
        boom_set_t set;

        if ((out[bank].set_mask | out[bank].clr_mask) == 0) continue;
        memset(&set, 0, sizeof(set));
        set.bank = (uint8_t)bank;
        set.cause = (uint8_t)out[bank].cause;
        set.set_mask = out[bank].set_mask;
        set.clr_mask = out[bank].clr_mask;
        for (nz = 0; nz < PLAN_MAX_NOZZLES && nz < BOOM_MAX_NOZZLES; nz++) {
            set.tag[nz].window_id = out[bank].tag[nz].window_id;
            set.tag[nz].planned_s_m = out[bank].tag[nz].planned_s_m;
            set.tag[nz].u_n = out[bank].tag[nz].u_n;
            set.tag[nz].u_e = out[bank].tag[nz].u_e;
        }
        if (boom_call(BOOM_DEVCTL_SET, &set, sizeof(set)) != EOK) {
            boom_lost(now);
            return;
        }
        sent = 1;
    }
    /* Nothing changed: tell the driver's dead-man watchdog that we are alive. */
    if (!sent && boom_call(BOOM_DEVCTL_KEEPALIVE, NULL, 0) != EOK) boom_lost(now);
}

static void run_command(const ctl_item_t *it)
{
    switch (it->cmd.op) {
    case CMD_START_RUN:
        core_start_run(&core, it->cmd.arg32 ? it->cmd.arg32 : it->run_id);
        break;
    case CMD_STOP_RUN:
        core_stop_run(&core);
        break;
    case CMD_SET_FALLBACK:
        core_set_fallback(&core, it->cmd.arg16);
        break;
    case CMD_ALL_OFF:
        core_all_off(&core);
        break;
    default:
        break;
    }
}

static void tick(int64_t now, core_tel_t *tel)
{
    static plan_out_t out[PLAN_BANKS];
    core_tel_t tmp;
    ctl_item_t it;
    spot_det_t det;
    spot_status_t st;
    int n;

    while (spsc_pop(&ctl_ring, &it)) {
        if (it.kind == CTL_CMD) run_command(&it);
        else core_on_heartbeat(&core, now, it.hb.frames_done, it.hb.flags);
    }

    /* Newest telemetry. If the writer is caught mid-update a few times in a row the
     * previous sample is kept for this tick. */
    seqlock_read(&tel_lock, &tel_shared, tel, &tmp, sizeof(*tel), 4);

    for (n = 0; n < DET_PER_TICK && spsc_pop(&det_ring, &det); n++)
        core_add_detection(&core, &det, tel, now);

    memset(out, 0, sizeof(out));
    core_tick(&core, tel, now, out);
    boom_apply(out, now);

    memset(&st, 0, sizeof(st));
    core_fill_status(&core, &st);
    st.qnx_ns = (uint64_t)now;
    st.offset_ns = atomic_load_explicit(&offset_ns, memory_order_relaxed);
    st.overruns = overruns;
    st.tel_rx = atomic_load_explicit(&tel_rx, memory_order_relaxed);
    st.det_rx = atomic_load_explicit(&det_rx, memory_order_relaxed);
    st.det_dropped = atomic_load_explicit(&det_dropped, memory_order_relaxed);
    st.boom_restarts = boom_restarts;
    st.boom_down_ms = (uint32_t)(boom_down_ns / 1000000ULL);
    seqlock_write(&status_lock, &status_shared, &st, sizeof(st));
}

static void *exec_thread(void *arg)
{
    static core_tel_t tel; /* last good telemetry snapshot */
    struct sigevent ev;
    struct itimerspec its;
    struct _pulse pulse;
    timer_t timer;
    int chid, coid;
    int64_t expected;

    (void)arg;
    pthread_setname_np(pthread_self(), "exec");

    if ((chid = ChannelCreate(0)) == -1 ||
        (coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0)) == -1) {
        logmsg(PROG, "exec channel: %s", strerror(errno));
        exit(EXIT_FAILURE);
    }
    SIGEV_PULSE_INIT(&ev, coid, exec_prio, PULSE_TICK, 0);
    if (timer_create(CLOCK_MONOTONIC, &ev, &timer) == -1) {
        logmsg(PROG, "timer_create: %s", strerror(errno));
        exit(EXIT_FAILURE);
    }
    its.it_value.tv_sec = tick_ns / 1000000000LL;
    its.it_value.tv_nsec = tick_ns % 1000000000LL;
    its.it_interval = its.it_value;

    boom_fd = open(BOOM_PATH_CTL, O_RDWR);
    if (boom_fd < 0 || boom_sync() != 0) boom_lost(mono_ns());

    expected = mono_ns() + tick_ns;
    if (timer_settime(timer, 0, &its, NULL) == -1) {
        logmsg(PROG, "timer_settime: %s", strerror(errno));
        exit(EXIT_FAILURE);
    }

    for (;;) {
        int64_t now;

        if (MsgReceivePulse(chid, &pulse, sizeof(pulse), NULL) == -1) continue;
        if (pulse.code != PULSE_TICK) continue;
        now = mono_ns();
        /* Self-diagnostic only: this tick started more than one period late. */
        if (now - expected > tick_ns) {
            overruns++;
            expected = now;
        }
        expected += tick_ns;
        tick(now, &tel);
    }
    return NULL;
}

/* ---- rx: the message-passing server ---------------------------------------------- */

#define ACCEL_TAU_S 0.15 /* low-pass of the velocity difference, see plan_accel_update() */

static void on_tel(const ipc_tel_t *m)
{
    static uint32_t seq;
    static plan_accel_t accel;
    core_tel_t t;

    memset(&t, 0, sizeof(t));
    t.valid = 1;
    t.seq = ++seq;
    t.t_rx_ns = m->t_rx_qnx_ns;
    t.state.n_m = m->n;
    t.state.e_m = m->e;
    t.state.vn_mps = m->vn;
    t.state.ve_mps = m->ve;
    t.state.yaw_rad = m->yaw;
    /* A constant lag of the PX4 estimate is not compensated on purpose: detections
     * are georeferenced with the same estimate, so it cancels between seeing a weed
     * and spraying it. */
    t.state.t_sample_ns = (int64_t)m->t_sample_px4_us * 1000LL;
    /* on the PX4 clock, so that a step of offset_ns does not change the estimator's dt;
     * only used when planner.accel_gain > 0 */
    plan_accel_update(&accel, &t.state, ACCEL_TAU_S);
    t.state.t_sample_ns += m->offset_ns;
    seqlock_write(&tel_lock, &tel_shared, &t, sizeof(t));
    atomic_store_explicit(&offset_ns, m->offset_ns, memory_order_relaxed);
    atomic_fetch_add_explicit(&tel_rx, 1, memory_order_relaxed);
}

static void on_det(const ipc_det_t *m)
{
    unsigned i;

    for (i = 0; i < m->hdr.count; i++) {
        if (spsc_push(&det_ring, &m->det[i]))
            atomic_fetch_add_explicit(&det_rx, 1, memory_order_relaxed);
        else
            atomic_fetch_add_explicit(&det_dropped, 1, memory_order_relaxed);
    }
}

static void rx_loop(name_attach_t *att)
{
    static ipc_msg_t msg;
    struct _msg_info info;
    ctl_item_t it;
    spot_status_t st, tmp;

    memset(&st, 0, sizeof(st));
    for (;;) {
        rcvid_t rcvid = MsgReceive(att->chid, &msg, sizeof(msg), &info);
        size_t len;

        if (rcvid == -1) continue;
        if (rcvid == 0) { /* pulse */
            if (msg.pulse.code == _PULSE_CODE_DISCONNECT) ConnectDetach(msg.pulse.scoid);
            continue;
        }
        if (msg.type == _IO_CONNECT) { /* name_open() of a client */
            MsgReply(rcvid, EOK, NULL, 0);
            continue;
        }
        if (msg.type > _IO_BASE && msg.type <= _IO_MAX) { /* other system messages */
            MsgError(rcvid, ENOSYS);
            continue;
        }
        len = (size_t)info.msglen;

        switch (msg.type) {
        case IPC_TEL:
            if (len < sizeof(ipc_tel_t)) break;
            on_tel(&msg.tel);
            MsgReply(rcvid, EOK, NULL, 0);
            continue;
        case IPC_DET:
            if (len < sizeof(ipc_hdr_t) + sizeof(spot_det_batch_t) ||
                msg.hdr.count > SPOT_DET_MAX ||
                len < sizeof(ipc_hdr_t) + sizeof(spot_det_batch_t) +
                          (size_t)msg.hdr.count * sizeof(spot_det_t))
                break;
            on_det(&msg.det);
            MsgReply(rcvid, EOK, NULL, 0);
            continue;
        case IPC_HB:
            if (len < sizeof(ipc_hb_t)) break;
            memset(&it, 0, sizeof(it));
            it.kind = CTL_HB;
            it.hb = msg.hb.hb;
            spsc_push(&ctl_ring, &it);
            MsgReply(rcvid, EOK, NULL, 0);
            continue;
        case IPC_CMD:
            if (len < sizeof(ipc_cmd_t)) break;
            memset(&it, 0, sizeof(it));
            it.kind = CTL_CMD;
            it.run_id = msg.hdr.run_id;
            it.cmd = msg.cmd.cmd;
            MsgReply(rcvid, spsc_push(&ctl_ring, &it) ? EOK : EAGAIN, NULL, 0);
            continue;
        case IPC_GET_STATUS:
            seqlock_read(&status_lock, &status_shared, &st, &tmp, sizeof(st), 16);
            MsgReply(rcvid, EOK, &st, sizeof(st));
            continue;
        default:
            MsgError(rcvid, ENOSYS);
            continue;
        }
        MsgError(rcvid, EINVAL); /* a known type with a wrong length */
    }
}

int main(int argc, char *argv[])
{
    static conf_t conf;
    const char *conf_path = SPOTON_CONF_DEFAULT;
    core_cfg_t cfg;
    name_attach_t *att;
    pthread_attr_t attr;
    pthread_t exec;
    uid_t uid = 0;
    gid_t gid = 0;
    int drop = 0, opt, rc, prio_override = 0;
    char err[96];
    const int no_abilities[] = { -1 };

    while ((opt = getopt(argc, argv, "c:U:p:")) != -1) {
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
        case 'p':
            prio_override = atoi(optarg);
            break;
        default:
            fprintf(stderr,
                    "usage: spraysched [-c spoton.conf] [-U uid:gid] [-p exec_priority]\n");
            return EXIT_FAILURE;
        }
    }

    if (conf_load_file(&conf, conf_path) != 0) {
        logmsg(PROG, "cannot read %s", conf_path);
        return EXIT_FAILURE;
    }
    if (sched_conf_to_core(&conf, &cfg, err, sizeof(err)) != 0) {
        logmsg(PROG, "%s: %s", conf_path, err);
        return EXIT_FAILURE;
    }
    tick_ns = (int64_t)(cfg.plan.tick_s * 1e9 + 0.5);
    exec_prio = prio_override > 0 ? prio_override : (int)conf_long(&conf, "sched.exec_prio", 60);

    core_init(&core, &cfg);
    seqlock_init(&tel_lock);
    seqlock_init(&status_lock);
    spsc_init(&det_ring, det_buf, DET_RING, sizeof(spot_det_t));
    spsc_init(&ctl_ring, ctl_buf, CTL_RING, sizeof(ctl_item_t));

    /* The name is registered while still root; the channel stays valid afterwards. */
    if ((att = name_attach(NULL, SPOTON_SCHED_NAME, 0)) == NULL) {
        logmsg(PROG, "name_attach %s: %s", SPOTON_SCHED_NAME, strerror(errno));
        return EXIT_FAILURE;
    }
    if (drop && drop_privileges(uid, gid, no_abilities) != 0) {
        logmsg(PROG, "cannot drop privileges: %s", strerror(errno));
        return EXIT_FAILURE;
    }

    if ((rc = fifo_attr(&attr, exec_prio)) != 0 ||
        (rc = pthread_create(&exec, &attr, exec_thread, NULL)) != 0) {
        logmsg(PROG, "exec thread at priority %d: %s", exec_prio, strerror(rc));
        return EXIT_FAILURE;
    }
    logmsg(PROG, "ready: tick %lld us, exec priority %d, %d nozzles, uid %d gid %d",
           (long long)(tick_ns / 1000), exec_prio, cfg.plan.n_nozzles, (int)getuid(),
           (int)getgid());

    pthread_setname_np(pthread_self(), "rx");
    rx_loop(att);
    return EXIT_SUCCESS;
}
