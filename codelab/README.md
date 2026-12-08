# Codelab: a fail-safe actuator device with a QNX resource manager

In this codelab you write a small QNX 8.0 driver that turns one valve into a file,
`/dev/valve`, and makes it safe: the valve can only stay open while the program that
opened it is alive. If that program crashes, is killed, or simply forgets to close
it, the driver closes the valve itself, at once, without any timeout or polling.

This is the pattern behind SpotOn's valve driver (`qnx/boom/boom.c`), cut down to what
a first resource manager needs. The code is two short C files, a header and a
Makefile:

| file | what it is |
|---|---|
| [`valve.c`](valve.c) | the driver: a resource manager for `/dev/valve` |
| [`valve.h`](valve.h) | the interface shared by the driver and its clients |
| [`valvectl.c`](valvectl.c) | a client: prints the driver's counters, or holds the valve open |
| [`Makefile`](Makefile) | builds both with `qcc` |

You will:

1. register a name in the path space with `resmgr_attach`,
2. turn `write()` and `read()` on that name into actions with `io_write` and `io_read`,
3. add a typed command of your own with `devctl`,
4. close the valve from `io_close_ocb` when the client that opened it goes away,
5. decide who may use the valve with an owner, a group and a mode.

Time: about 45 minutes. You need to know C; you do not need to know QNX.

## How a driver works on QNX

On QNX a driver is an ordinary process. It tells the process manager "I handle the
path `/dev/valve`". When any program calls `open("/dev/valve", ...)`, the C library
asks the process manager who handles that path and connects to that process. From then
on every `read()`, `write()`, `devctl()` and `close()` on the file descriptor is a
**message** to the driver, and the client waits until the driver replies. The driver
sits in a loop: receive a message, call the handler for its type, reply.

The `iofunc` and `dispatch` libraries do the bookkeeping. You fill a table of handler
functions; the library supplies sensible defaults for everything you leave out
(`open`, `stat`, `chmod`, ...). Each successful `open()` gets an **OCB** (open control
block), and every handler receives the OCB of the file descriptor the message came
from. That is how the driver tells its clients apart.

## What you need

- **QNX SDP 8.0** on a Linux host, with a licence (the free non-commercial licence from
  qnx.com works). Install it with QNX Software Center, then set up the tools in your
  shell:

  ```sh
  source ~/qnx800/qnxsdp-env.sh
  qcc -V        # lists the compiler variants, among them gcc_ntox86_64
  ```

- **A QNX 8.0 target** that you can reach with `ssh` and on which you can run commands
  as root with `sudo`. This codelab was checked on the SDP's *Quick Start Target Image
  for QEMU* (x86_64), user `qnxuser`, started with `scripts/run_qnx_vm.sh start` from
  this repository (main [README](../README.md), *Build and run*; `scripts/run_qnx_vm.sh
  ip` prints its address). Any other QNX 8.0 target works the same way.

In the commands below, `TARGET` stands for the target's address.

## Build and copy

On the host, in this repository:

```sh
make -C codelab
```

```
qcc -Vgcc_ntox86_64 -std=gnu11 -Wall -Wextra -Werror -O2 -o valve valve.c
qcc -Vgcc_ntox86_64 -std=gnu11 -Wall -Wextra -Werror -O2 -o valvectl valvectl.c
```

For an aarch64 target such as a Raspberry Pi, build with
`make -C codelab CC='qcc -Vgcc_ntoaarch64le'` (we built it that way but ran it only on
the x86_64 target).

Copy both programs to the target and log in:

```sh
scp codelab/valve codelab/valvectl qnxuser@TARGET:
ssh qnxuser@TARGET
```

All the remaining commands run on the target, in `qnxuser`'s home directory. The
outputs below are copied from one such session. For a command that ends in `&`, which
runs in the background, bash also prints a job line such as `[1] 7974944`, and another
when the job ends; the outputs leave those lines out. The driver's own messages can
appear after your prompt: press Enter for a fresh one.

## Step 1: put a name in the path space

The end of [`valve.c`](valve.c), `main()`, does four things:

```c
dpp = dispatch_create();                         /* a channel to receive messages on */
iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs,
                 _RESMGR_IO_NFUNCS, &io_funcs);  /* default handlers for every message */
io_funcs.write = io_write;                       /* ... and our own for four of them */
io_funcs.read = io_read;
io_funcs.devctl = io_devctl;
io_funcs.close_ocb = io_close_ocb;

iofunc_attr_init(&attr, S_IFCHR | 0660, NULL, NULL);   /* a character device, mode 0660 */
attr.uid = 0;                                          /* owner root (step 5) */
attr.gid = gid;                                        /* group from -g */

resmgr_attach(dpp, &rattr, "/dev/valve", _FTYPE_ANY, 0,
              &connect_funcs, &io_funcs, &attr);       /* the name */
```

and then loops forever in `dispatch_block()` (wait for a message) and
`dispatch_handler()` (call the right handler and reply).

Attaching a name to the path space needs a privilege that root has, so start the
driver with `sudo`. `-g` names the group that may use the valve; use your own group for
now (`id -g` prints its number). Starting it in the background (`&`) keeps its messages
in your terminal:

```sh
id
sudo ./valve -g $(id -g) &
ls -l /dev/valve
```

```
uid=1000(qnxuser) gid=1000(qnxuser) groups=1000(qnxuser),27(sudo),2001(abuild),36(screen),521(sensor)
[valve] /dev/valve ready: owner root, group 1000, mode 0660
crw-rw----  1 root qnxuser 0,   1 2026-12-08 16:43 /dev/valve
```

Without `sudo` the process manager refuses the name:

```
$ ./valve -g 1000
resmgr_attach /dev/valve: Operation not permitted
```

## Step 2: `write()` opens the valve, `read()` tells its state

`io_write()` receives the bytes a client writes. It takes one byte: `1` opens the valve,
`0` closes it, anything else is an error. It also remembers **which open file** opened
the valve, in `owner`; step 4 needs that.

```c
static int io_write(resmgr_context_t *ctp, io_write_t *msg, RESMGR_OCB_T *ocb)
{
    ...
    if ((rc = iofunc_write_verify(ctp, msg, ocb, NULL)) != EOK) return rc; /* opened for writing? */
    ...
    resmgr_msgread(ctp, &c, 1, sizeof(msg->i));    /* the data follows the message header */
    if (c == '1') { set_valve(1, "write"); owner = ocb; }
    else if (c == '0') { set_valve(0, "write"); owner = NULL; }
    else return EINVAL;
    _IO_SET_WRITE_NBYTES(ctp, nbytes);             /* tell the client all of it was taken */
    return _RESMGR_NPARTS(0);                      /* reply with no data */
}
```

`io_read()` answers `open` or `closed`, and then end of file, so that `cat` stops.
`set_valve()` stands for the hardware: a real driver would set a GPIO line there. Here
it prints what it does, with the time since the target booted.

Open the file on descriptor 3 of your shell, so that it stays open between commands,
and drive the valve through it:

```sh
cat /dev/valve
exec 3>/dev/valve
echo 1 >&3
cat /dev/valve
echo 0 >&3
cat /dev/valve
exec 3>&-
```

```
closed
[valve 2666.240] OPEN (write)
open
[valve 2666.467] closed (write)
closed
```

Now do it the short way:

```sh
echo 1 > /dev/valve
cat /dev/valve
```

```
[valve 2666.701] OPEN (write)
[valve 2666.701] closed (the file that opened it was closed: fail-safe)
closed
```

The valve opened and closed again in the same millisecond. `echo 1 > /dev/valve` opens
the file, writes, and closes it, and the driver closes the valve when the file that
opened it is closed. That is step 4, already at work. It is why this codelab keeps the
file open on descriptor 3.

A byte other than `0` or `1` is refused with the error that `io_write` returned:

```
$ echo x > /dev/valve
-bash: echo: write error: Invalid argument
```

## Step 3: a command of your own with `devctl()`

Reads and writes carry bytes. For anything with a structure, QNX drivers define
`devctl()` commands. [`valve.h`](valve.h) defines one that returns the driver's
counters:

```c
typedef struct {
    uint32_t open;     /* 1 while the valve is open */
    uint32_t opened;   /* how many times it was opened */
    uint32_t failsafe; /* how many times it was closed because its client went away */
} valve_status_t;

#define VALVE_DEVCTL_STATUS __DIOF(_DCMD_MISC, 0x01, valve_status_t)
```

`__DIOF` builds the command number from a class (`_DCMD_MISC`), a number of our own
(`0x01`), the direction of the data (**F**rom the driver to the client) and its size.
The driver lets the library handle the standard commands first and answers its own:

```c
static int io_devctl(resmgr_context_t *ctp, io_devctl_t *msg, RESMGR_OCB_T *ocb)
{
    if ((rc = iofunc_devctl_default(ctp, msg, ocb)) != _RESMGR_DEFAULT) return rc;
    if (msg->i.dcmd != VALVE_DEVCTL_STATUS) return ENOTTY;   /* not ours */
    memcpy(_DEVCTL_DATA(msg->o), &status, sizeof(status));  /* data behind the reply header */
    memset(&msg->o, 0, sizeof(msg->o));
    msg->o.nbytes = sizeof(status);
    return _RESMGR_PTR(ctp, &msg->o, sizeof(msg->o) + sizeof(status));
}
```

The client, [`valvectl.c`](valvectl.c), calls it like this. Note that `devctl()`
returns an error number, not -1 and `errno`:

```c
if ((rc = devctl(fd, VALVE_DEVCTL_STATUS, &st, sizeof(st), NULL)) != EOK) ...
```

```sh
./valvectl status
```

```
valve: closed, times opened: 2, fail-safe closes: 1
```

## Step 4: the fail-safe in `io_close_ocb()`

When the last file descriptor that refers to one `open()` of the file is closed, the
driver receives a close message for that OCB. This happens when the client calls
`close()`, when it exits, and also when it dies: the kernel closes every file of a
process that ends, however it ends, and the driver receives the same message.

```c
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
```

`valvectl hold` opens the valve and then waits forever without closing anything. Start
it in the background, check the valve, and kill it with `SIGKILL`, which a program
cannot catch or ignore:

```sh
./valvectl hold &
cat /dev/valve
slay -s KILL valvectl
cat /dev/valve
./valvectl status
```

```
[valve 2666.954] OPEN (write)
valvectl 8081442 holds the valve open; end this process to see the fail-safe
open
[valve 2667.992] closed (the file that opened it was closed: fail-safe)
closed
valve: closed, times opened: 3, fail-safe closes: 2
```

There is no heartbeat, no timeout and no polling: the driver acts on the close message
that the kernel delivers for the dead client. (`slay` is QNX's tool to signal
processes by name; plain `kill` with the process number works too.)

What this does not cover is a client that is alive but stuck while it holds the file
open: its file is never closed. SpotOn's driver adds a watchdog for that case (below).

## Step 5: who may use the valve

`iofunc_attr_init()` and the two lines after it gave the device an owner (root), a
group (`-g`) and a mode (0660: read and write for the owner and the group, nothing for
anyone else). The default `open` handler that `iofunc_func_init()` installed checks
every `open()` against them, as for any file. Restart the driver with a group you are
not in:

```sh
sudo slay valve
sudo ./valve -g 4242 &
ls -l /dev/valve
cat /dev/valve
echo 1 > /dev/valve
sudo cat /dev/valve
```

```
[valve] /dev/valve ready: owner root, group 4242, mode 0660
crw-rw----  1 root 4242 0,   1 2026-12-08 16:51 /dev/valve
cat: /dev/valve: Permission denied
-bash: /dev/valve: Permission denied
closed
```

Root may still open it. The default `chmod` handler lets the owner change the mode, as
for a file, and this opens the valve to everyone:

```sh
sudo chmod 0666 /dev/valve
ls -l /dev/valve
cat /dev/valve
```

```
crw-rw-rw-  1 root 4242 0,   1 2026-12-08 16:51 /dev/valve
closed
```

The mode lives in the driver's memory, in `attr`: a driver that starts again starts
with 0660.

Stop the driver when you are done:

```sh
sudo slay valve
```

## From this codelab to SpotOn's valve driver

SpotOn's driver, [`qnx/boom/boom.c`](../qnx/boom/boom.c), is the same pattern with more
of it:

| this codelab | `qnx/boom/boom.c` |
|---|---|
| one valve, `/dev/valve` | 4 or 8 nozzles, `/dev/boom/0` to `/dev/boom/7`, plus `/dev/boom/ctl` and `/dev/boom/events` (`attach_path`) |
| `write()` of `1` or `0` | the same per nozzle, and `devctl` commands that set several nozzles of a bank at once with a tag (`io_devctl`, `qnx/common/boom_api.h`) |
| `VALVE_DEVCTL_STATUS` | `BOOM_DEVCTL_GET` (state and counters), `BOOM_DEVCTL_SET`, `BOOM_DEVCTL_KEEPALIVE`, `BOOM_DEVCTL_ALL_OFF` |
| fail-safe in `io_close_ocb` | the same: every valve closes when the scheduler's connection closes, cause `CTRL_GONE` (`io_close_ocb`) |
| (none) | a watchdog for a scheduler that is alive but silent: a timer pulse in the dispatch loop closes every valve after `watchdog_ms` without a keep-alive (`start_watchdog`, `watchdog_pulse`) |
| (none) | `/dev/boom/events`: blocking reads that the driver answers later, when an edge happens (`io_read`, `serve_waiters`, `io_unblock`) |
| (none) | the valve state in a shared memory object, so that a restarted driver finds valves left open and closes them (`map_hardware`) |
| runs as root | starts as root, keeps only the abilities it needs and switches to an unprivileged user (`qnx/common/qutil.c`: `drop_privileges`); only group `spray` may drive the valves |

## If something goes wrong

| you see | cause |
|---|---|
| `error: dereferencing 'void *' pointer` when building your own driver | `<sys/dispatch.h>` was included before `<sys/iofunc.h>`. `<sys/iofunc.h>` must come first, so that the handlers' OCB argument (`RESMGR_OCB_T`) is an `iofunc_ocb_t` and not `void`. |
| `resmgr_attach /dev/valve: Operation not permitted` | the driver does not run as root (step 1) |
| `Permission denied` on `/dev/valve` | you are not root and not in the device's group (step 5) |
| a second `valve` started without an error, and `/dev/valve` answers with fresh counters | QNX lets several drivers attach one path. The newest answers, and the older ones keep running. `sudo slay -f valve` stops them all (without `-f`, `slay` asks before it signals several processes of one name) |
| `devctl: Inappropriate I/O control operation` | the client and the driver were built from different `valve.h` |

## Further reading

QNX documentation, *Writing a Resource Manager* and the library reference entries for
`resmgr_attach()`, `iofunc_func_init()`, `iofunc_attr_init()`, `devctl()` and
`iofunc_close_ocb_default()`.
