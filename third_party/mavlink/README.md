# MAVLink C library v2

`qnx/bridge/tel_parse.c` uses the header-only MAVLink C library (common dialect)
to parse PX4 telemetry and to build the heartbeat and message-rate requests.

- Source: https://github.com/mavlink/c_library_v2
- Pinned commit: `1a82fdbcbb05c6b6004056fec99c99d700e079b6`
- License: the generated C headers are MIT licensed (see `COPYING` in
  https://github.com/mavlink/mavlink).

The headers are not committed here. Fetch them once with:

    scripts/fetch_mavlink.sh

which places them in `third_party/mavlink/c_library_v2/`.
