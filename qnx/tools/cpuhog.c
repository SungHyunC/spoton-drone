/*
 * cpuhog - controlled CPU load for the SpotOn priority experiment (E4).
 *
 * Starts threads that spin at one SCHED_FIFO priority for a limited time. Every
 * thread SpotOn needs for spraying, and the network stack that feeds them, is
 * designed to sit above this load; the experiment checks that SpotOn's own spray
 * metrics do not change. It measures nothing about the operating system.
 *
 *   cpuhog [-n threads] [-p priority] [-d seconds]
 *     -n  number of spinning threads (default: one per CPU)
 *     -p  SCHED_FIFO priority, 1..63 (default 15, sched.cpuhog_prio in the config)
 *     -d  duration, default 20 s, at most 60 s. The limit is not optional: a
 *         runaway FIFO spinner would make the guest unusable.
 */
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "../common/qutil.h"

#define MAX_THREADS  16
#define MAX_SECONDS  60

static atomic_int stop;

static void *spin(void *arg)
{
    volatile unsigned long x = 0;

    (void)arg;
    while (!atomic_load_explicit(&stop, memory_order_relaxed)) x++;
    return NULL;
}

int main(int argc, char *argv[])
{
    pthread_t th[MAX_THREADS];
    pthread_attr_t attr;
    struct timespec end;
    long ncpu = sysconf(_SC_NPROCESSORS_ONLN);
    int n = ncpu > 0 ? (int)ncpu : 1, prio = 15, seconds = 20, opt, i, rc;

    while ((opt = getopt(argc, argv, "n:p:d:")) != -1) {
        switch (opt) {
        case 'n':
            n = atoi(optarg);
            break;
        case 'p':
            prio = atoi(optarg);
            break;
        case 'd':
            seconds = atoi(optarg);
            break;
        default:
            fprintf(stderr, "usage: cpuhog [-n threads] [-p priority] [-d seconds]\n");
            return EXIT_FAILURE;
        }
    }
    if (n < 1 || n > MAX_THREADS || prio < 1 || prio > 63 || seconds < 1 || seconds > MAX_SECONDS) {
        fprintf(stderr, "cpuhog: need 1..%d threads, priority 1..63, 1..%d seconds\n", MAX_THREADS,
                MAX_SECONDS);
        return EXIT_FAILURE;
    }

    /* The main thread is the timekeeper: it must outrank the spinners or it would
     * never get to stop them. */
    if ((rc = self_fifo(prio < 63 ? prio + 1 : 63)) != 0) {
        fprintf(stderr, "cpuhog: cannot raise the timekeeper: %s\n", strerror(rc));
        return EXIT_FAILURE;
    }
    if (prio == 63) prio = 62;

    if ((rc = fifo_attr(&attr, prio)) != 0) {
        fprintf(stderr, "cpuhog: thread attributes: %s\n", strerror(rc));
        return EXIT_FAILURE;
    }
    for (i = 0; i < n; i++) {
        if ((rc = pthread_create(&th[i], &attr, spin, NULL)) != 0) {
            fprintf(stderr, "cpuhog: pthread_create: %s\n", strerror(rc));
            n = i;
            break;
        }
    }
    printf("cpuhog: %d threads at SCHED_FIFO %d for %d s\n", n, prio, seconds);
    fflush(stdout);

    clock_gettime(CLOCK_MONOTONIC, &end);
    end.tv_sec += seconds;
    while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &end, NULL) == EINTR) continue;

    atomic_store(&stop, 1);
    for (i = 0; i < n; i++) pthread_join(th[i], NULL);
    printf("cpuhog: done\n");
    return EXIT_SUCCESS;
}
