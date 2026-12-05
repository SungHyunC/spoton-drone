# Host-side C tests and the libraries the Python tests load. Uses the host compiler,
# not qcc: everything built here is the OS-independent part of the QNX programs.
CC      ?= gcc
CFLAGS  ?= -std=c11 -O2 -g -Wall -Wextra -Werror
BUILD   := build
PLAN    := ../qnx/spraysched/plan.c
CORE    := ../qnx/spraysched/core.c
SCONF   := ../qnx/spraysched/sched_conf.c
CONF    := ../qnx/common/conf.c
CSYNC   := ../qnx/common/clocksync.c
BRIDGE  := ../qnx/bridge/spot_rx.c ../qnx/bridge/tel_parse.c
MAVLINK := ../third_party/mavlink/c_library_v2
HDRS    := $(wildcard ../qnx/spraysched/*.h ../qnx/common/*.h ../qnx/bridge/*.h)

.PHONY: all test lib clean
all: test lib

test: $(BUILD)/test_plan $(BUILD)/test_core $(BUILD)/test_clocksync $(BUILD)/test_lockfree \
      $(BUILD)/proto_sizes
	$(BUILD)/test_plan
	$(BUILD)/test_core
	$(BUILD)/test_clocksync
	$(BUILD)/test_lockfree
	$(BUILD)/proto_sizes

lib: $(BUILD)/libspotplan.so $(BUILD)/libspotbridge.so

$(BUILD)/test_plan: test_plan.c $(PLAN) $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -o $@ test_plan.c $(PLAN) -lm

$(BUILD)/test_core: test_core.c $(CORE) $(PLAN) $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -o $@ test_core.c $(CORE) $(PLAN) -lm

$(BUILD)/test_clocksync: test_clocksync.c $(CSYNC) $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -o $@ test_clocksync.c $(CSYNC) -lm

$(BUILD)/test_lockfree: test_lockfree.c $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -pthread -o $@ test_lockfree.c

$(BUILD)/proto_sizes: proto_sizes.c $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -o $@ proto_sizes.c

# planner + executor core + config mapping + clock sync, loaded by host/spoton/refsched.py
$(BUILD)/libspotplan.so: $(PLAN) $(CORE) $(SCONF) $(CONF) $(CSYNC) $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -fPIC -shared -o $@ $(PLAN) $(CORE) $(SCONF) $(CONF) $(CSYNC) -lm

# packet validation and MAVLink parsing of the bridge, loaded by tests/test_bridge_parse.py
$(BUILD)/libspotbridge.so: $(BRIDGE) $(HDRS) | $(BUILD)
	@test -f $(MAVLINK)/common/mavlink.h || { echo "run scripts/fetch_mavlink.sh first"; exit 1; }
	$(CC) $(CFLAGS) -I$(MAVLINK) -fPIC -shared -o $@ $(BRIDGE) -lm

$(BUILD):
	mkdir -p $(BUILD)

clean:
	rm -rf $(BUILD)
