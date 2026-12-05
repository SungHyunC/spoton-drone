/*
 * boomctl - command-line client of the /dev/boom valve driver.
 *
 *   boomctl state            print the output registers and the driver counters
 *   boomctl alloff           close every valve (cause MANUAL)
 *   boomctl events [-n]      print valve edges as they happen; -n skips the edges
 *                            that are already in the driver's ring
 *   boomctl waitopen [K [S]] return when K (default 1) nozzles of bank 0 are open at
 *                            the same time, or fail after S (default 30) seconds.
 *                            The fault scripts use it to kill a process while spray
 *                            is flowing.
 */
#include <devctl.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "../common/boom_api.h"
#include "../common/spoton_proto.h"

static const char *cause_name(unsigned cause)
{
    static const char *names[] = { "PLAN", "TEL_STALE", "DET_STALE", "WATCHDOG", "MANUAL",
                                   "RESTART", "BLANKET", "STOP", "SLOW", "CTRL_GONE" };

    return cause < sizeof(names) / sizeof(names[0]) ? names[cause] : "?";
}

static void print_edges(const boom_edge_t *e, size_t n)
{
    size_t i;

    for (i = 0; i < n; i++)
        printf("%llu.%06llu bank %u nozzle %u %s cause %s window %u s %.3f\n",
               (unsigned long long)(e[i].qnx_ns / 1000000000ULL),
               (unsigned long long)(e[i].qnx_ns % 1000000000ULL / 1000ULL), e[i].bank,
               e[i].nozzle, e[i].state ? "ON " : "OFF", cause_name(e[i].cause), e[i].window_id,
               (double)e[i].planned_s_m);
    fflush(stdout);
}

static int cmd_state(void)
{
    boom_state_t st;
    int fd = open(BOOM_PATH_CTL, O_RDONLY), rc;

    if (fd < 0) {
        perror(BOOM_PATH_CTL);
        return EXIT_FAILURE;
    }
    if ((rc = devctl(fd, BOOM_DEVCTL_GET, &st, sizeof(st), NULL)) != EOK) {
        fprintf(stderr, "BOOM_DEVCTL_GET: %s\n", strerror(rc));
        return EXIT_FAILURE;
    }
    printf("out: bank0 0x%x bank1 0x%x bank2 0x%x\n", st.out[0], st.out[1], st.out[2]);
    printf("edges_total %u edge_overruns %u watchdog_trips %u restarts %u\n", st.edges_total,
           st.edge_overruns, st.watchdog_trips, st.restarts);
    return EXIT_SUCCESS;
}

static int cmd_alloff(void)
{
    uint32_t cause = CAUSE_MANUAL;
    int fd = open(BOOM_PATH_CTL, O_RDWR), rc;

    if (fd < 0) {
        perror(BOOM_PATH_CTL);
        return EXIT_FAILURE;
    }
    if ((rc = devctl(fd, BOOM_DEVCTL_ALL_OFF, &cause, sizeof(cause), NULL)) != EOK) {
        fprintf(stderr, "BOOM_DEVCTL_ALL_OFF: %s\n", strerror(rc));
        return EXIT_FAILURE;
    }
    return EXIT_SUCCESS;
}

static int cmd_events(int new_only)
{
    static boom_edge_t buf[64];
    int fd = open(BOOM_PATH_EVENTS, O_RDONLY | (new_only ? O_NONBLOCK : 0));
    ssize_t n;

    if (fd < 0) {
        perror(BOOM_PATH_EVENTS);
        return EXIT_FAILURE;
    }
    if (new_only) {
        while (read(fd, buf, sizeof(buf)) > 0) continue; /* discard what is already there */
        fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) & ~O_NONBLOCK);
    }
    while ((n = read(fd, buf, sizeof(buf))) > 0) print_edges(buf, (size_t)n / sizeof(buf[0]));
    if (n < 0) perror("read");
    return EXIT_FAILURE; /* the stream only ends when the driver goes away */
}

static int cmd_waitopen(int want, unsigned seconds)
{
    static boom_edge_t buf[64];
    int fd = open(BOOM_PATH_EVENTS, O_RDONLY | O_NONBLOCK);
    uint32_t open_mask = 0;
    ssize_t n;
    size_t i;

    if (fd < 0) {
        perror(BOOM_PATH_EVENTS);
        return EXIT_FAILURE;
    }
    while (read(fd, buf, sizeof(buf)) > 0) continue; /* start from now */
    fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) & ~O_NONBLOCK);
    alarm(seconds); /* the default action of SIGALRM ends the wait */
    while ((n = read(fd, buf, sizeof(buf))) > 0) {
        for (i = 0; i < (size_t)n / sizeof(buf[0]); i++) {
            if (buf[i].bank != 0 || buf[i].nozzle >= 32) continue;
            if (buf[i].state)
                open_mask |= 1u << buf[i].nozzle;
            else
                open_mask &= ~(1u << buf[i].nozzle);
            if (__builtin_popcount(open_mask) >= want) return EXIT_SUCCESS;
        }
    }
    return EXIT_FAILURE;
}

int main(int argc, char *argv[])
{
    if (argc >= 2 && strcmp(argv[1], "state") == 0) return cmd_state();
    if (argc >= 2 && strcmp(argv[1], "alloff") == 0) return cmd_alloff();
    if (argc >= 2 && strcmp(argv[1], "events") == 0)
        return cmd_events(argc >= 3 && strcmp(argv[2], "-n") == 0);
    if (argc >= 2 && strcmp(argv[1], "waitopen") == 0)
        return cmd_waitopen(argc >= 3 ? atoi(argv[2]) : 1,
                            argc >= 4 ? (unsigned)atoi(argv[3]) : 30);
    fprintf(stderr, "usage: boomctl state | alloff | events [-n] | waitopen [K [S]]\n");
    return EXIT_FAILURE;
}
