# QNX evidence

Where SpotOn uses QNX-specific features, with what each one is for. The README
has the short form of this table, with the times at which the demo video shows them.
The sorter scene runs the same binaries, so every row holds for it as well.

Where the code uses QNX-specific features.

| feature | file: function | used for |
|---|---|---|
| Resource manager (`dispatch_create`, `iofunc_func_init`, `iofunc_attr_init`, `resmgr_attach`, `dispatch_block`, `dispatch_handler`) | `qnx/boom/boom.c`: `main`, `attach_path` | the valves are files: `echo 1 > /dev/boom/2` |
| Custom `devctl` commands | `qnx/common/boom_api.h`; `qnx/boom/boom.c`: `io_devctl` | set several nozzles of a bank at once with a tag (window, planned position), keep-alive, all off, read state |
| Blocking read with a deferred reply (`_RESMGR_NOREPLY`, later `MsgReply`), unblock handling (`MsgInfo`, `_NTO_MI_UNBLOCK_REQ`) | `qnx/boom/boom.c`: `io_read`, `serve_waiters`, `io_unblock`, `io_close_ocb` | `/dev/boom/events` streams valve edges to readers |
| Extended OCB (`iofunc_funcs_t` with `ocb_calloc`/`ocb_free`) | `qnx/boom/boom.c`: `boom_ocb_calloc`, `boom_ocb_free` | every reader has its own position in the edge log; the driver knows which client drives the valves |
| Close of a client's connection, also when the client is killed (`close_ocb` handler) | `qnx/boom/boom.c`: `io_close_ocb` | the driver closes every valve the moment the scheduler process is gone, without waiting for a timeout |
| Synchronous message passing (`name_attach`, `MsgReceive`, `MsgReply`, `MsgError`; `name_open`, `MsgSend`) | `qnx/spraysched/main.c`: `rx_loop`; `qnx/bridge/bridge.c`: `sched_send` | bridge to scheduler IPC with priority inheritance |
| Pulses and timers (`ChannelCreate`, `ConnectAttach`, `SIGEV_PULSE_INIT`, `timer_create`, `MsgReceivePulse`) | `qnx/spraysched/main.c`: `exec_thread` | the 1 ms executor tick |
| Pulse handler in the dispatch loop (`pulse_attach`, `message_connect`, `timer_create`) | `qnx/boom/boom.c`: `start_watchdog`, `watchdog_pulse` | dead-man watchdog of the valve driver |
| Kernel timeout on a message (`TimerTimeout` with `_NTO_TIMEOUT_SEND \| _NTO_TIMEOUT_REPLY`) | `qnx/spraysched/main.c`: `boom_call` | the executor never waits more than 5 ms for the driver |
| `SCHED_FIFO` priorities | `qnx/common/qutil.c`: `fifo_attr`, `self_fifo`; used in all three processes | importance order of the threads (table above) |
| `SCHED_SPORADIC` (`sched_ss_low_priority`, `sched_ss_repl_period`, `sched_ss_init_budget`, `sched_ss_max_repl`) | `qnx/bridge/bridge.c`: `start_det_sporadic` | limits the CPU share of the detection receiver |
| `procmgr_ability` and dropping root (`setgid`, `setuid`) | `qnx/common/qutil.c`: `drop_privileges`; called from `main` in `boom.c`, `spraysched/main.c`, `bridge.c` | all three processes run as non-root users |
| Path permissions (uid, gid, mode in `iofunc_attr_t`) | `qnx/boom/boom.c`: `attach_path`, `main` | only group `spray` may drive valves; the bridge (group `spraylog`) may only read the edge stream |
| Shared memory object (`shm_open`, `mmap`) | `qnx/boom/boom.c`: `map_hardware` | virtual valve registers that survive a restart of the driver |
| System Launch and Monitor | `qnx/slm/spoton-slm.xml` | ordered start (boom, spraysched, bridge); restart of the process that died, and only that one (`stateless` dependencies) |
| UDP sockets (io-sock, `-lsocket`) | `qnx/bridge/bridge.c`: `udp_socket`, `tel_rx_thread`, `det_rx_thread`, `out_tx_thread` | MAVLink and SPOT traffic |

`qnx/tools/spotsup.c` is a small supervisor of our own (`posix_spawn`, `waitpid`) with
the same start order and restart behaviour. The experiment script uses it when it needs
to start the processes with non-default options.
