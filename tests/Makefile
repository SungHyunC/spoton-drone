# Host-side C tests and the offline planner library. Uses the host compiler, not qcc.
CC      ?= gcc
CFLAGS  ?= -std=c11 -O2 -g -Wall -Wextra -Werror
BUILD   := build
PLAN    := ../qnx/spraysched/plan.c
CORE    := ../qnx/spraysched/core.c
CSYNC   := ../qnx/common/clocksync.c
HDRS    := ../qnx/spraysched/plan.h ../qnx/spraysched/core.h ../qnx/common/spoton_proto.h \
           ../qnx/common/clocksync.h

.PHONY: all test lib clean
all: test lib

test: $(BUILD)/test_plan $(BUILD)/test_core $(BUILD)/test_clocksync $(BUILD)/proto_sizes
	$(BUILD)/test_plan
	$(BUILD)/test_core
	$(BUILD)/test_clocksync
	$(BUILD)/proto_sizes

lib: $(BUILD)/libspotplan.so

$(BUILD)/test_plan: test_plan.c $(PLAN) $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -o $@ test_plan.c $(PLAN) -lm

$(BUILD)/test_core: test_core.c $(CORE) $(PLAN) $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -o $@ test_core.c $(CORE) $(PLAN) -lm

$(BUILD)/test_clocksync: test_clocksync.c $(CSYNC) $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -o $@ test_clocksync.c $(CSYNC) -lm

$(BUILD)/proto_sizes: proto_sizes.c $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -o $@ proto_sizes.c

$(BUILD)/libspotplan.so: $(PLAN) $(CORE) $(CSYNC) $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -fPIC -shared -o $@ $(PLAN) $(CORE) $(CSYNC) -lm

$(BUILD):
	mkdir -p $(BUILD)

clean:
	rm -rf $(BUILD)
