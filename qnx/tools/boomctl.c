/*
 * boomctl - command-line client of the /dev/boom valve driver.
 *
 *   boomctl state            print the output registers and the driver counters
 *   boomctl alloff           close every valve (cause MANUAL)
 *   boomctl events [-n]      print valve edges as they happen; -n skips the edges
 *                            that are already in the driver's ring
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

int main(int argc, char *argv[])
{
    if (argc >= 2 && strcmp(argv[1], "state") == 0) return cmd_state();
    if (argc >= 2 && strcmp(argv[1], "alloff") == 0) return cmd_alloff();
    if (argc >= 2 && strcmp(argv[1], "events") == 0)
        return cmd_events(argc >= 3 && strcmp(argv[2], "-n") == 0);
    fprintf(stderr, "usage: boomctl state | alloff | events [-n]\n");
    return EXIT_FAILURE;
}
