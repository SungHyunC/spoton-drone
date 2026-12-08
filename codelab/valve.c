/*
 * valve.c - a QNX resource manager that makes one valve a file: /dev/valve
 *
 *   echo 1 >&3 (fd 3 open on /dev/valve)   open the valve      io_write
 *   cat /dev/valve                          "open" or "closed"  io_read
 *   valvectl status                         counters            io_devctl
 *
 * The safety rule: the valve stays open only while the file that opened it stays
 * open. When that file is closed - by the client, or by the kernel because the
 * client exited or was killed - the driver closes the valve (io_close_ocb).
 * Who may use the valve is the file's owner, group and mode: root, -g GID, 0660.
 *
 * Build: qcc -Vgcc_ntox86_64 -o valve valve.c
 * Run:   ./valve -g GID &     (as root: attaching a path name needs that ability)
 */
/* <sys/iofunc.h> comes before <sys/dispatch.h>: it makes the handlers' OCB argument
 * (RESMGR_OCB_T) an iofunc_ocb_t instead of void. */
#include <sys/iofunc.h>
#include <sys/dispatch.h>

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "valve.h"

static valve_status_t status;
static iofunc_ocb_t  *owner; /* the open file whose write opened the valve */

/* Stands for the hardware: a real driver would set a GPIO line here. */
static void set_valve(int open, const char *why)
{
    struct timespec ts;

    if ((uint32_t)open == status.open) return;
    status.open = (uint32_t)open;
    if (open) status.opened++;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    printf("[valve %ld.%03ld] %s (%s)\n", (long)ts.tv_sec, ts.tv_nsec / 1000000L,
           open ? "OPEN" : "closed", why);
    fflush(stdout);
}

/* Step 2: write() on /dev/valve arrives here as a message. */
static int io_write(resmgr_context_t *ctp, io_write_t *msg, RESMGR_OCB_T *ocb)
{
    size_t nbytes = _IO_WRITE_GET_NBYTES(msg);
    char c;
    int rc;

    if ((rc = iofunc_write_verify(ctp, msg, ocb, NULL)) != EOK) return rc;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    if (nbytes == 0 || resmgr_msgread(ctp, &c, 1, sizeof(msg->i)) != 1) return EINVAL;
    if (c == '1') {
        set_valve(1, "write");
        owner = ocb;
    } else if (c == '0') {
        set_valve(0, "write");
        owner = NULL;
    } else {
        return EINVAL;
    }
    _IO_SET_WRITE_NBYTES(ctp, nbytes); /* all of it was taken */
    return _RESMGR_NPARTS(0);
}

/* Step 2: read() returns the state as text, then end of file. */
static int io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    const char *text = status.open ? "open\n" : "closed\n";
    size_t len = strlen(text), off = (size_t)ocb->offset, n;
    int rc;

    if ((rc = iofunc_read_verify(ctp, msg, ocb, NULL)) != EOK) return rc;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    n = off >= len ? 0 : len - off;
    if (n > _IO_READ_GET_NBYTES(msg)) n = _IO_READ_GET_NBYTES(msg);
    ocb->offset += (off_t)n;
    _IO_SET_READ_NBYTES(ctp, n);
    if (n == 0) return _RESMGR_NPARTS(0); /* end of file: cat stops */
    return _RESMGR_PTR(ctp, (void *)(text + off), n);
}

/* Step 3: our own devctl() command, for what does not fit read and write. */
static int io_devctl(resmgr_context_t *ctp, io_devctl_t *msg, RESMGR_OCB_T *ocb)
{
    int rc;

    if ((rc = iofunc_devctl_default(ctp, msg, ocb)) != _RESMGR_DEFAULT) return rc;
    if (msg->i.dcmd != VALVE_DEVCTL_STATUS) return ENOTTY;
    memcpy(_DEVCTL_DATA(msg->o), &status, sizeof(status)); /* behind the reply header */
    memset(&msg->o, 0, sizeof(msg->o));
    msg->o.nbytes = sizeof(status);
    return _RESMGR_PTR(ctp, &msg->o, sizeof(msg->o) + sizeof(status));
}

/* Step 4: the last close of an open file, also when the kernel closes it for a
 * client that died. No client is left to close the valve: the driver does. */
static int io_close_ocb(resmgr_context_t *ctp, void *reserved, RESMGR_OCB_T *ocb)
{
    if (ocb == owner) {
        owner = NULL;
        if (status.open) {
            status.failsafe++;
            set_valve(0, "the file that opened it was closed: fail-safe");
        }
    }
    return iofunc_close_ocb_default(ctp, reserved, ocb);
}

int main(int argc, char *argv[])
{
    static resmgr_connect_funcs_t connect_funcs;
    static resmgr_io_funcs_t      io_funcs;
    static iofunc_attr_t          attr;
    resmgr_attr_t                 rattr;
    dispatch_t                   *dpp;
    dispatch_context_t           *ctp;
    gid_t                         gid = getgid();
    int                           opt;

    while ((opt = getopt(argc, argv, "g:")) != -1) {
        if (opt != 'g') {
            fprintf(stderr, "usage: valve [-g gid]\n");
            return EXIT_FAILURE;
        }
        gid = (gid_t)atoi(optarg);
    }

    /* Step 1: a dispatch loop, default handlers for every message, our own for four. */
    if ((dpp = dispatch_create()) == NULL) {
        perror("dispatch_create");
        return EXIT_FAILURE;
    }
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &io_funcs);
    io_funcs.write = io_write;
    io_funcs.read = io_read;
    io_funcs.devctl = io_devctl;
    io_funcs.close_ocb = io_close_ocb;

    /* Step 5: the device's owner, group and mode; open() is checked against them. */
    iofunc_attr_init(&attr, S_IFCHR | 0660, NULL, NULL);
    attr.uid = 0;
    attr.gid = gid;

    memset(&rattr, 0, sizeof(rattr));
    rattr.nparts_max = 1;
    rattr.msg_max_size = 2048;
    if (resmgr_attach(dpp, &rattr, "/dev/valve", _FTYPE_ANY, 0, &connect_funcs, &io_funcs,
                      &attr) == -1) {
        perror("resmgr_attach /dev/valve");
        return EXIT_FAILURE;
    }
    printf("[valve] /dev/valve ready: owner root, group %d, mode 0660\n", (int)gid);
    fflush(stdout);

    ctp = dispatch_context_alloc(dpp);
    for (;;) {
        if ((ctp = dispatch_block(ctp)) == NULL) {
            perror("dispatch_block");
            return EXIT_FAILURE;
        }
        dispatch_handler(ctp);
    }
}
