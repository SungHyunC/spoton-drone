/* qutil.c - see qutil.h. QNX only. */
#include "qutil.h"

#include <errno.h>
#include <grp.h>
#include <sched.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <sys/procmgr.h>

int64_t mono_ns(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}

void logmsg(const char *prog, const char *fmt, ...)
{
    va_list ap;

    fprintf(stderr, "%s: ", prog);
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
}

int parse_ids(const char *text, uid_t *uid, gid_t *gid)
{
    char *end;
    long u, g;

    u = strtol(text, &end, 10);
    if (end == text || *end != ':') return -1;
    text = end + 1;
    g = strtol(text, &end, 10);
    if (end == text || *end != '\0' || u < 0 || g < 0) return -1;
    *uid = (uid_t)u;
    *gid = (gid_t)g;
    return 0;
}

int drop_privileges(uid_t uid, gid_t gid, const int *abilities)
{
    int i;

    if (geteuid() != 0) return 0;

    /* Abilities are allowed for the non-root identity first; setuid() itself needs
     * PROCMGR_AID_SETUID, so nothing is denied for root before the switch. */
    for (i = 0; abilities != NULL && abilities[i] >= 0; i++) {
        int rc = procmgr_ability(0,
                                 PROCMGR_ADN_NONROOT | PROCMGR_AOP_ALLOW | (unsigned)abilities[i],
                                 PROCMGR_AID_EOL);
        if (rc != EOK) {
            errno = rc;
            return -1;
        }
    }
    if (setgroups(1, &gid) != 0) return -1;
    if (setgid(gid) != 0) return -1;
    if (setuid(uid) != 0) return -1;
    return 0;
}

int fifo_attr(pthread_attr_t *attr, int prio)
{
    struct sched_param sp = { 0 };
    int rc;

    if ((rc = pthread_attr_init(attr)) != 0) return rc;
    if ((rc = pthread_attr_setinheritsched(attr, PTHREAD_EXPLICIT_SCHED)) != 0) return rc;
    if ((rc = pthread_attr_setschedpolicy(attr, SCHED_FIFO)) != 0) return rc;
    sp.sched_priority = prio;
    return pthread_attr_setschedparam(attr, &sp);
}

int self_fifo(int prio)
{
    struct sched_param sp = { 0 };

    sp.sched_priority = prio;
    return pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
}
