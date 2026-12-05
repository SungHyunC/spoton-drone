/*
 * Smallest possible check of the QNX toolchain and guest (milestone M0):
 *
 *     qcc -Vgcc_ntox86_64 -o hello tests/qnx_hello/hello.c
 *
 * Prints what the system says about itself, using one QNX-only interface (the system
 * page) so that it cannot be mistaken for a host build.
 */
#include <stdio.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>
#include <sys/utsname.h>

int main(void)
{
    struct utsname u;

    if (uname(&u) != 0) {
        perror("uname");
        return 1;
    }
    printf("hello from %s %s (%s) on %s, %u cpu(s)\n", u.sysname, u.release, u.version, u.machine,
           (unsigned)_syspage_ptr->num_cpu);
    return 0;
}
