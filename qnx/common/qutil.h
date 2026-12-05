/*
 * qutil.h - small helpers shared by the QNX programs (QNX only).
 */
#ifndef SPOTON_QUTIL_H
#define SPOTON_QUTIL_H

#include <pthread.h>
#include <stdint.h>
#include <sys/types.h>

/* CLOCK_MONOTONIC in nanoseconds. Every time in the QNX programs comes from here. */
int64_t mono_ns(void);

/* Message to stderr with the program name, like "boom: text". */
void logmsg(const char *prog, const char *fmt, ...) __attribute__((format(printf, 2, 3)));

/*
 * Parse "uid:gid" (numbers). Returns 0, or -1 if the text is malformed.
 */
int parse_ids(const char *text, uid_t *uid, gid_t *gid);

/*
 * Give up root: keep only the listed procmgr abilities for the new non-root
 * identity (list ends with -1; may be just -1), then set group and user.
 * Returns 0 on success, -1 with errno set otherwise. A no-op when not root.
 */
int drop_privileges(uid_t uid, gid_t gid, const int *abilities);

/*
 * Thread attributes for an explicitly scheduled SCHED_FIFO thread. Returns 0 or an
 * errno value.
 */
int fifo_attr(pthread_attr_t *attr, int prio);

/* Make the calling thread SCHED_FIFO at prio. Returns 0 or an errno value. */
int self_fifo(int prio);

#endif /* SPOTON_QUTIL_H */
