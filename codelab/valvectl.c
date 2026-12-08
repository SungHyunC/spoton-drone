/*
 * valvectl.c - a client of /dev/valve (codelab/README.md).
 *
 *   valvectl status   print the driver's counters (devctl VALVE_DEVCTL_STATUS)
 *   valvectl hold     open the valve and keep it open until this process ends
 *
 * Build: qcc -Vgcc_ntox86_64 -o valvectl valvectl.c
 */
#include <devctl.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include "valve.h"

int main(int argc, char *argv[])
{
    const char *cmd = argc > 1 ? argv[1] : "status";
    int fd, rc;

    if (strcmp(cmd, "status") == 0) {
        valve_status_t st;

        if ((fd = open("/dev/valve", O_RDONLY)) == -1) {
            perror("open /dev/valve");
            return 1;
        }
        if ((rc = devctl(fd, VALVE_DEVCTL_STATUS, &st, sizeof(st), NULL)) != EOK) {
            fprintf(stderr, "devctl: %s\n", strerror(rc));
            return 1;
        }
        printf("valve %s, opened %u times, closed by the fail-safe %u times\n",
               st.open ? "open" : "closed", (unsigned)st.opened, (unsigned)st.failsafe);
        close(fd);
        return 0;
    }
    if (strcmp(cmd, "hold") == 0) {
        if ((fd = open("/dev/valve", O_WRONLY)) == -1 || write(fd, "1", 1) != 1) {
            perror("/dev/valve");
            return 1;
        }
        printf("valvectl %d holds the valve open; end this process to see the fail-safe\n",
               (int)getpid());
        fflush(stdout);
        for (;;) pause(); /* never closes fd itself */
    }
    fprintf(stderr, "usage: valvectl status | hold\n");
    return 2;
}
