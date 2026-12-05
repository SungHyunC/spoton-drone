# Host-side C tests and the offline planner library. Uses the host compiler, not qcc.
CC      ?= gcc
CFLAGS  ?= -std=c11 -O2 -g -Wall -Wextra -Werror
BUILD   := build
PLAN    := ../qnx/spraysched/plan.c
HDRS    := ../qnx/spraysched/plan.h ../qnx/common/spoton_proto.h

.PHONY: all test lib clean
all: test lib

test: $(BUILD)/test_plan $(BUILD)/proto_sizes
	$(BUILD)/test_plan
	$(BUILD)/proto_sizes

lib: $(BUILD)/libspotplan.so

$(BUILD)/test_plan: test_plan.c $(PLAN) $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -o $@ test_plan.c $(PLAN) -lm

$(BUILD)/proto_sizes: proto_sizes.c $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -o $@ proto_sizes.c

$(BUILD)/libspotplan.so: $(PLAN) $(HDRS) | $(BUILD)
	$(CC) $(CFLAGS) -fPIC -shared -o $@ $(PLAN) -lm

$(BUILD):
	mkdir -p $(BUILD)

clean:
	rm -rf $(BUILD)
