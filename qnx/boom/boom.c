/*
 * boom.c - /dev/boom: resource manager for the (virtual) spray valve banks.
 *
 * Built like the GPIO driver of a real valve bank (docs/SPEC.md section 4.3):
 *
 *   /dev/boom/ctl      devctl API (boom_api.h): set and clear nozzles of one bank in
 *                      one call, keep-alive, all off, read state
 *   /dev/boom/0..N-1   one text file per nozzle of bank 0:
 *                      `echo 1 > /dev/boom/2` opens it (cause MANUAL), `cat` reads it
 *   /dev/boom/events   binary stream of boom_edge_t records; read() blocks until an
 *                      edge exists (the reply is deferred), O_NONBLOCK gives EAGAIN
 *
 * The output registers live in a shared memory object, so like real hardware they
 * keep their value when the driver dies. A restarted driver finds valves that were
 * left open and closes them (cause RESTART).
 *
 * Two things close the valves when the process that drives them stops doing so:
 *
 *   - It went away (exit, kill, or it closed /dev/boom/ctl): the close of its
 *     connection reaches io_close_ocb(), which closes every valve at once (cause
 *     CTRL_GONE). No timeout is involved.
 *   - It is still there but silent (hung, or starved of CPU): the dead-man watchdog, a
 *     10 ms timer pulse, closes every valve (cause WATCHDOG) when a valve is open and
 *     no SET or KEEPALIVE arrived for boom.watchdog_ms.
 *
 * Single-threaded: all state is owned by the dispatch loop, so there are no locks.
 *
 * Usage: boom [-c spoton.conf] [-U uid:gid] [-g events_gid]
 *   -U  drop root after the paths are attached; ctl and the nozzle files get this
 *       owner and group, mode 0660
 *   -g  group of /dev/boom/events, mode 0640 (default: the gid of -U)
 */
struct boom_ocb;
#define IOFUNC_OCB_T struct boom_ocb

/* <sys/iofunc.h> must come before <sys/dispatch.h> and <sys/resmgr.h>: it is the header
 * that turns IOFUNC_OCB_T into the OCB type of the I/O handlers (RESMGR_OCB_T), and
 * <sys/resmgr.h> on its own defines that type as void. */
#include <sys/iofunc.h>

#include <devctl.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/dispatch.h>
#include <sys/mman.h>
#include <sys/neutrino.h>
#include <sys/resmgr.h>
#include <sys/stat.h>

#include "../common/boom_api.h"
#include "../common/conf.h"
#include "../common/qutil.h"
#include "../common/spoton_proto.h"

/* QNX 8.0: receive ids are 64-bit (rcvid_t). Older SDKs used int. */
#ifndef __RCVID_T_SIZE
typedef int rcvid_t;
#endif

/* QNX 8.0 names the devctl data area _IO_INPUT_PAYLOAD / _IO_OUTPUT_PAYLOAD. */
#ifdef _IO_INPUT_PAYLOAD
#define DEVCTL_IN(msg)  _IO_INPUT_PAYLOAD(msg)
#define DEVCTL_OUT(msg) _IO_OUTPUT_PAYLOAD(msg)
#else
#define DEVCTL_IN(msg)  _DEVCTL_DATA((msg)->i)
#define DEVCTL_OUT(msg) _DEVCTL_DATA((msg)->o)
#endif

#define PROG          "boom"
#define MAX_WAITERS   8
#define READ_CHUNK    64            /* edge records per read() */
#define WD_PERIOD_NS  10000000LL    /* watchdog check period */

typedef struct boom_ocb {
    iofunc_ocb_t hdr;
    uint64_t     next_edge;         /* events: index of the next record for this reader */
    int          controller;        /* ctl: this client has sent SET or KEEPALIVE */
} boom_ocb_t;

typedef struct {
    rcvid_t     rcvid;
    boom_ocb_t *ocb;
    size_t      max_records;
} waiter_t;

enum { KIND_CTL, KIND_EVENTS, KIND_NOZZLE };

/* ---- driver state (dispatch thread only) --------------------------------- */

static boom_hw_t *hw;                               /* the "hardware" registers */
static boom_edge_t ring[BOOM_EDGE_RING];
static uint64_t edge_head;                          /* total edges ever written */
static uint32_t edge_overruns, watchdog_trips;
static int64_t  last_alive_ns;
static int64_t  watchdog_ns = 50000000LL;
static int      n_nozzles = 4;
static uint32_t nozzle_mask = 0xF;

static iofunc_attr_t attr_ctl, attr_events, attr_nozzle[BOOM_MAX_NOZZLES];
static iofunc_funcs_t ocb_funcs;
static iofunc_mount_t mountpoint;
static waiter_t waiters[MAX_WAITERS];
static int n_waiters;

static int attr_kind(const iofunc_attr_t *a, int *nozzle)
{
    if (a == &attr_ctl) return KIND_CTL;
    if (a == &attr_events) return KIND_EVENTS;
    *nozzle = (int)(a - attr_nozzle);
    return KIND_NOZZLE;
}

/* ---- edges ---------------------------------------------------------------- */

static size_t copy_edges(boom_ocb_t *ocb, boom_edge_t *dst, size_t max)
{
    size_t n = 0;

    if (edge_head - ocb->next_edge > BOOM_EDGE_RING) {
        ocb->next_edge = edge_head - BOOM_EDGE_RING; /* this reader was too slow */
        edge_overruns++;
    }
    while (n < max && ocb->next_edge < edge_head) {
        dst[n++] = ring[ocb->next_edge % BOOM_EDGE_RING];
        ocb->next_edge++;
    }
    return n;
}

static void serve_waiters(void)
{
    static boom_edge_t out[READ_CHUNK];
    int i = 0;

    while (i < n_waiters) {
        size_t n = copy_edges(waiters[i].ocb, out, waiters[i].max_records);

        if (n == 0) {
            i++;
            continue;
        }
        MsgReply(waiters[i].rcvid, (long)(n * sizeof(boom_edge_t)), out, n * sizeof(boom_edge_t));
        waiters[i] = waiters[--n_waiters];
    }
}

static void drop_waiter_rcvid(rcvid_t rcvid, int error)
{
    int i;

    for (i = 0; i < n_waiters; i++) {
        if (waiters[i].rcvid == rcvid) {
            MsgError(rcvid, error);
            waiters[i] = waiters[--n_waiters];
            return;
        }
    }
}

/*
 * Write the output register of one bank and record an edge for every bit that
 * changed. This is the only place the registers are written.
 */
static void apply(unsigned bank, uint32_t set, uint32_t clr, unsigned cause, const boom_tag_t *tag)
{
    uint32_t old = hw->out[bank];
    uint32_t now = ((old | set) & ~clr) & nozzle_mask;
    uint32_t changed = old ^ now;
    int64_t t;
    int nz;

    if (changed == 0) return;
    hw->out[bank] = now;                        /* the register write */
    t = mono_ns();
    for (nz = 0; nz < n_nozzles; nz++) {
        boom_edge_t *e;

        if (!(changed & (1u << nz))) continue;
        e = &ring[edge_head % BOOM_EDGE_RING];
        memset(e, 0, sizeof(*e));
        e->qnx_ns = (uint64_t)t;
        if (tag != NULL) {
            e->window_id = tag[nz].window_id;
            e->planned_s_m = tag[nz].planned_s_m;
            e->u_n = tag[nz].u_n;
            e->u_e = tag[nz].u_e;
        }
        e->bank = (uint8_t)bank;
        e->nozzle = (uint8_t)nz;
        e->state = (now >> nz) & 1u;
        e->cause = (uint8_t)cause;
        edge_head++;
    }
    serve_waiters();
}

static void all_off(unsigned cause)
{
    unsigned bank;

    for (bank = 0; bank < BOOM_MAX_BANKS; bank++) apply(bank, 0, ~0u, cause, NULL);
}

static int any_open(void)
{
    return (hw->out[0] | hw->out[1] | hw->out[2]) != 0;
}

/* ---- OCB allocation: each open of /dev/boom/events has its own read position ---- */

static IOFUNC_OCB_T *boom_ocb_calloc(resmgr_context_t *ctp, IOFUNC_ATTR_T *attr)
{
    boom_ocb_t *ocb = calloc(1, sizeof(*ocb));

    (void)ctp;
    (void)attr;
    /* A new reader starts at the oldest record still in the ring, so the edges a
     * restarted driver wrote before anybody could open the stream are not lost. */
    if (ocb != NULL && edge_head > BOOM_EDGE_RING) ocb->next_edge = edge_head - BOOM_EDGE_RING;
    return ocb;
}

static void boom_ocb_free(IOFUNC_OCB_T *ocb)
{
    free(ocb);
}

/* ---- I/O handlers --------------------------------------------------------- */

static int reply_text(resmgr_context_t *ctp, size_t want, boom_ocb_t *ocb, const char *text)
{
    size_t len = strlen(text);
    size_t off = (size_t)ocb->hdr.offset;
    size_t n = off >= len ? 0 : len - off;

    if (n > want) n = want;
    ocb->hdr.offset += (off_t)n;
    _IO_SET_READ_NBYTES(ctp, n);
    if (n == 0) return _RESMGR_NPARTS(0);
    return _RESMGR_PTR(ctp, (void *)(text + off), n);
}

static int io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    static char text[160];
    static boom_edge_t out[READ_CHUNK];
    int status, nz = 0, nonblock = 0;
    size_t want;

    if ((status = iofunc_read_verify(ctp, msg, &ocb->hdr, &nonblock)) != EOK) return status;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    want = (size_t)_IO_READ_GET_NBYTES(msg);

    switch (attr_kind(ocb->hdr.attr, &nz)) {
    case KIND_NOZZLE:
        snprintf(text, sizeof(text), "%u\n", (hw->out[0] >> nz) & 1u);
        return reply_text(ctp, want, ocb, text);

    case KIND_CTL:
        snprintf(text, sizeof(text),
                 "out 0x%x 0x%x 0x%x edges %llu overruns %u watchdog_trips %u restarts %u\n",
                 hw->out[0], hw->out[1], hw->out[2], (unsigned long long)edge_head,
                 edge_overruns, watchdog_trips, hw->restarts);
        return reply_text(ctp, want, ocb, text);

    default: { /* KIND_EVENTS */
        size_t max = want / sizeof(boom_edge_t);
        size_t n;

        if (max == 0) return EINVAL;        /* buffer smaller than one record */
        if (max > READ_CHUNK) max = READ_CHUNK;
        n = copy_edges(ocb, out, max);
        if (n > 0) {
            _IO_SET_READ_NBYTES(ctp, n * sizeof(boom_edge_t));
            return _RESMGR_PTR(ctp, out, n * sizeof(boom_edge_t));
        }
        if (nonblock) return EAGAIN;
        if (n_waiters >= MAX_WAITERS) return EBUSY;
        /* Nothing to read: leave the client reply-blocked and answer from apply(). */
        waiters[n_waiters].rcvid = ctp->rcvid;
        waiters[n_waiters].ocb = ocb;
        waiters[n_waiters].max_records = max;
        n_waiters++;
        return _RESMGR_NOREPLY;
    }
    }
}

static int io_write(resmgr_context_t *ctp, io_write_t *msg, RESMGR_OCB_T *ocb)
{
    char buf[8];
    int status, nz = 0;
    size_t nbytes, n, i;

    if ((status = iofunc_write_verify(ctp, msg, &ocb->hdr, NULL)) != EOK) return status;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    if (attr_kind(ocb->hdr.attr, &nz) != KIND_NOZZLE) return ENOSYS;

    nbytes = (size_t)_IO_WRITE_GET_NBYTES(msg);
    n = nbytes < sizeof(buf) ? nbytes : sizeof(buf);
    if (resmgr_msgread(ctp, buf, n, sizeof(msg->i)) == -1) return errno;
    for (i = 0; i < n; i++) {
        if (buf[i] == '1') {
            apply(0, 1u << nz, 0, CAUSE_MANUAL, NULL);
            break;
        }
        if (buf[i] == '0') {
            apply(0, 0, 1u << nz, CAUSE_MANUAL, NULL);
            break;
        }
        if (buf[i] != ' ' && buf[i] != '\n' && buf[i] != '\t') return EINVAL;
    }
    _IO_SET_WRITE_NBYTES(ctp, nbytes);
    return _RESMGR_NPARTS(0);
}

static int io_devctl(resmgr_context_t *ctp, io_devctl_t *msg, RESMGR_OCB_T *ocb)
{
    int status, nz = 0;
    size_t reply_bytes = 0, in_bytes;
    void *data;

    if ((status = iofunc_devctl_default(ctp, msg, &ocb->hdr)) != _RESMGR_DEFAULT) return status;
    if (attr_kind(ocb->hdr.attr, &nz) != KIND_CTL) return ENOTTY;
    data = DEVCTL_IN(msg);
    /* bytes of input data that really arrived with the message */
    in_bytes = (size_t)ctp->info.msglen > sizeof(msg->i)
                   ? (size_t)ctp->info.msglen - sizeof(msg->i) : 0;

    switch (msg->i.dcmd) {
    case BOOM_DEVCTL_SET: {
        const boom_set_t *set = data;

        if (!(ocb->hdr.ioflag & _IO_FLAG_WR)) return EBADF;
        if (in_bytes < sizeof(*set)) return EINVAL;
        if (set->bank >= BOOM_MAX_BANKS) return EINVAL;
        ocb->controller = 1;
        last_alive_ns = mono_ns();
        apply(set->bank, set->set_mask, set->clr_mask, set->cause, set->tag);
        break;
    }
    case BOOM_DEVCTL_KEEPALIVE:
        if (!(ocb->hdr.ioflag & _IO_FLAG_WR)) return EBADF;
        ocb->controller = 1;
        last_alive_ns = mono_ns();
        break;
    case BOOM_DEVCTL_ALL_OFF: {
        uint32_t cause;

        if (!(ocb->hdr.ioflag & _IO_FLAG_WR)) return EBADF;
        if (in_bytes < sizeof(cause)) return EINVAL;
        memcpy(&cause, data, sizeof(cause));
        last_alive_ns = mono_ns();
        all_off(cause);
        break;
    }
    case BOOM_DEVCTL_GET: {
        boom_state_t st;

        memset(&st, 0, sizeof(st));
        memcpy(st.out, hw->out, sizeof(st.out));
        st.edges_total = (uint32_t)edge_head;
        st.edge_overruns = edge_overruns;
        st.watchdog_trips = watchdog_trips;
        st.restarts = hw->restarts;
        memcpy(DEVCTL_OUT(msg), &st, sizeof(st));
        reply_bytes = sizeof(st);
        break;
    }
    default:
        return ENOTTY;
    }

    /* the reply data sits right behind the reply header, so the header is cleared
     * field by field and not with memset over the union */
    msg->o.ret_val = 0;
    msg->o.nbytes = (uint32_t)reply_bytes;
    return _RESMGR_PTR(ctp, &msg->o, sizeof(msg->o) + reply_bytes);
}

/* A reply-blocked reader was hit by a signal or a timeout: let it go. */
static int io_unblock(resmgr_context_t *ctp, io_pulse_t *msg, RESMGR_OCB_T *ocb)
{
    struct _msg_info info;
    int status;

    if ((status = iofunc_unblock_default(ctp, msg, &ocb->hdr)) != _RESMGR_DEFAULT) return status;
    /* the client may have been answered between the unblock pulse and now */
    if (MsgInfo(ctp->rcvid, &info) == -1 || !(info.flags & _NTO_MI_UNBLOCK_REQ))
        return _RESMGR_NOREPLY;
    drop_waiter_rcvid(ctp->rcvid, EINTR);
    return _RESMGR_NOREPLY;
}

static int io_close_ocb(resmgr_context_t *ctp, void *reserved, RESMGR_OCB_T *ocb)
{
    int i = 0;

    while (i < n_waiters) {
        if (waiters[i].ocb == ocb) {
            MsgError(waiters[i].rcvid, EBADF);
            waiters[i] = waiters[--n_waiters];
        } else {
            i++;
        }
    }
    /* The process that was driving the valves closed its connection: it exited, it was
     * killed, or it gave up on this driver. Nobody is left to close what it opened, and
     * a successor that starts within the watchdog time would keep the watchdog quiet
     * without knowing that these valves are open. */
    if (ocb->controller && any_open()) {
        logmsg(PROG, "the controller is gone with valves open (0x%x 0x%x 0x%x): closing",
               hw->out[0], hw->out[1], hw->out[2]);
        all_off(CAUSE_CTRL_GONE);
    }
    return iofunc_close_ocb_default(ctp, reserved, &ocb->hdr);
}

/* ---- watchdog -------------------------------------------------------------- */

static int watchdog_pulse(message_context_t *ctp, int code, unsigned flags, void *handle)
{
    (void)ctp;
    (void)code;
    (void)flags;
    (void)handle;
    if (any_open()) {
        int64_t silent_ns = mono_ns() - last_alive_ns;

        if (silent_ns > watchdog_ns) {
            /* The edge records say how long the scheduler had been silent, so the
             * reaction time can be reported from the edge log alone. */
            boom_tag_t tag[BOOM_MAX_NOZZLES];
            unsigned bank;
            int nz;

            memset(tag, 0, sizeof(tag));
            for (nz = 0; nz < BOOM_MAX_NOZZLES; nz++)
                tag[nz].planned_s_m = (float)((double)silent_ns / 1e6);
            watchdog_trips++;
            for (bank = 0; bank < BOOM_MAX_BANKS; bank++) apply(bank, 0, ~0u, CAUSE_WATCHDOG, tag);
        }
    }
    return 0;
}

static int start_watchdog(dispatch_t *dpp, int prio)
{
    struct sigevent ev;
    struct itimerspec its;
    timer_t timer;
    int code, coid;

    if ((code = pulse_attach(dpp, MSG_FLAG_ALLOC_PULSE, 0, watchdog_pulse, NULL)) == -1) return -1;
    if ((coid = message_connect(dpp, MSG_FLAG_SIDE_CHANNEL)) == -1) return -1;
    SIGEV_PULSE_INIT(&ev, coid, prio, code, 0);
    if (timer_create(CLOCK_MONOTONIC, &ev, &timer) == -1) return -1;
    its.it_value.tv_sec = 0;
    its.it_value.tv_nsec = WD_PERIOD_NS;
    its.it_interval = its.it_value;
    return timer_settime(timer, 0, &its, NULL);
}

/* ---- start-up ---------------------------------------------------------------- */

static int map_hardware(void)
{
    int fd = shm_open(BOOM_SHM_NAME, O_RDWR | O_CREAT, 0600);

    if (fd == -1) return -1;
    if (ftruncate(fd, sizeof(boom_hw_t)) == -1) {
        close(fd);
        return -1;
    }
    hw = mmap(NULL, sizeof(boom_hw_t), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    return hw == MAP_FAILED ? -1 : 0;
}

static int attach_path(dispatch_t *dpp, resmgr_attr_t *rattr, const char *path,
                       resmgr_connect_funcs_t *cf, resmgr_io_funcs_t *iof, iofunc_attr_t *attr,
                       mode_t mode, uid_t uid, gid_t gid)
{
    iofunc_attr_init(attr, S_IFNAM | mode, NULL, NULL);
    attr->uid = uid;
    attr->gid = gid;
    attr->mount = &mountpoint;
    return resmgr_attach(dpp, rattr, path, _FTYPE_ANY, 0, cf, iof, attr);
}

int main(int argc, char *argv[])
{
    static conf_t conf;
    static resmgr_connect_funcs_t connect_funcs;
    static resmgr_io_funcs_t io_funcs;
    const char *conf_path = SPOTON_CONF_DEFAULT;
    resmgr_attr_t rattr;
    dispatch_t *dpp;
    dispatch_context_t *ctp;
    uid_t uid = getuid();
    gid_t gid = getgid(), events_gid = (gid_t)-1;
    int drop = 0, opt, nz, wd_prio;
    char path[32];
    const int no_abilities[] = { -1 };

    while ((opt = getopt(argc, argv, "c:U:g:")) != -1) {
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
        case 'g':
            events_gid = (gid_t)strtol(optarg, NULL, 10);
            break;
        default:
            fprintf(stderr, "usage: boom [-c spoton.conf] [-U uid:gid] [-g events_gid]\n");
            return EXIT_FAILURE;
        }
    }
    if (events_gid == (gid_t)-1) events_gid = gid;

    if (conf_load_file(&conf, conf_path) != 0) {
        logmsg(PROG, "cannot read %s", conf_path);
        return EXIT_FAILURE;
    }
    n_nozzles = (int)conf_long(&conf, "boom.n_nozzles", 4);
    if (n_nozzles < 1 || n_nozzles > BOOM_MAX_NOZZLES) {
        logmsg(PROG, "boom.n_nozzles out of range");
        return EXIT_FAILURE;
    }
    nozzle_mask = (1u << n_nozzles) - 1u;
    watchdog_ns = conf_long(&conf, "boom.watchdog_ms", 50) * 1000000LL;
    wd_prio = (int)conf_long(&conf, "sched.boom_wd_prio", 55);

    if (map_hardware() != 0) {
        logmsg(PROG, "shm %s: %s", BOOM_SHM_NAME, strerror(errno));
        return EXIT_FAILURE;
    }
    /* Valves left open by a driver that died are closed before anything else. */
    hw->restarts++;
    last_alive_ns = mono_ns();
    if (any_open()) {
        logmsg(PROG, "outputs were left open (0x%x 0x%x 0x%x): closing", hw->out[0], hw->out[1],
               hw->out[2]);
        all_off(CAUSE_RESTART);
    }

    if ((dpp = dispatch_create()) == NULL) {
        logmsg(PROG, "dispatch_create: %s", strerror(errno));
        return EXIT_FAILURE;
    }
    memset(&rattr, 0, sizeof(rattr));
    rattr.nparts_max = 1;
    rattr.msg_max_size = 2048;

    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &io_funcs);
    io_funcs.read = io_read;
    io_funcs.write = io_write;
    io_funcs.devctl = io_devctl;
    io_funcs.unblock = io_unblock;
    io_funcs.close_ocb = io_close_ocb;

    memset(&ocb_funcs, 0, sizeof(ocb_funcs));
    ocb_funcs.nfuncs = _IOFUNC_NFUNCS;
    ocb_funcs.ocb_calloc = boom_ocb_calloc;
    ocb_funcs.ocb_free = boom_ocb_free;
    iofunc_mount_init(&mountpoint, sizeof(mountpoint));
    mountpoint.funcs = &ocb_funcs;

    if (attach_path(dpp, &rattr, BOOM_PATH_CTL, &connect_funcs, &io_funcs, &attr_ctl, 0660, uid,
                    gid) == -1 ||
        attach_path(dpp, &rattr, BOOM_PATH_EVENTS, &connect_funcs, &io_funcs, &attr_events, 0640,
                    uid, events_gid) == -1) {
        logmsg(PROG, "resmgr_attach: %s", strerror(errno));
        return EXIT_FAILURE;
    }
    for (nz = 0; nz < n_nozzles; nz++) {
        snprintf(path, sizeof(path), "%s/%d", BOOM_PATH_DIR, nz);
        if (attach_path(dpp, &rattr, path, &connect_funcs, &io_funcs, &attr_nozzle[nz], 0660, uid,
                        gid) == -1) {
            logmsg(PROG, "resmgr_attach %s: %s", path, strerror(errno));
            return EXIT_FAILURE;
        }
    }
    if (start_watchdog(dpp, wd_prio) != 0) {
        logmsg(PROG, "watchdog timer: %s", strerror(errno));
        return EXIT_FAILURE;
    }

    /* Everything that needs root is done: paths attached, registers mapped. */
    if (drop && drop_privileges(uid, gid, no_abilities) != 0) {
        logmsg(PROG, "cannot drop privileges: %s", strerror(errno));
        return EXIT_FAILURE;
    }
    logmsg(PROG, "ready: %d nozzles, watchdog %lld ms, uid %d gid %d, start #%u", n_nozzles,
           (long long)(watchdog_ns / 1000000LL), (int)getuid(), (int)getgid(), hw->restarts);

    ctp = dispatch_context_alloc(dpp);
    if (ctp == NULL) {
        logmsg(PROG, "dispatch_context_alloc: %s", strerror(errno));
        return EXIT_FAILURE;
    }
    for (;;) {
        if ((ctp = dispatch_block(ctp)) == NULL) {
            logmsg(PROG, "dispatch_block: %s", strerror(errno));
            return EXIT_FAILURE;
        }
        dispatch_handler(ctp);
    }
}
