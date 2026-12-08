/*
 * valve.h - the interface of /dev/valve, shared by the driver (valve.c) and its
 * clients (valvectl.c). See codelab/README.md.
 */
#ifndef VALVE_H
#define VALVE_H

#include <devctl.h>
#include <stdint.h>

typedef struct {
    uint32_t open;     /* 1 while the valve is open */
    uint32_t opened;   /* how many times it was opened */
    uint32_t failsafe; /* how many times it was closed because its client went away */
} valve_status_t;

/* devctl() command: read the status. __DIOF: data flows From the driver to the client. */
#define VALVE_DEVCTL_STATUS __DIOF(_DCMD_MISC, 0x01, valve_status_t)

#endif
