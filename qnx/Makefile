# SpotOn programs for QNX 8.0 (x86_64). Needs the QNX SDP 8.0 environment:
#
#     source ~/qnx800/qnxsdp-env.sh
#     scripts/fetch_mavlink.sh        # once: MAVLink C headers for the bridge
#     make -C qnx
#
# Output: qnx/build/{boom,spraysched,bridge,boomctl,cpuhog,spotsup}
QCC     ?= qcc
TARGET  ?= gcc_ntox86_64
CFLAGS  ?= -O2 -g
CFLAGS  += -V$(TARGET) -std=gnu11 -D_QNX_SOURCE -Wall -Wextra -Werror
BUILD   := build
MAVLINK := ../third_party/mavlink/c_library_v2

COMMON  := common/conf.c common/qutil.c
HDRS    := $(wildcard common/*.h spraysched/*.h bridge/*.h)
PROGS   := boom spraysched bridge boomctl cpuhog spotsup

.PHONY: all clean check-env
all: check-env $(addprefix $(BUILD)/,$(PROGS))

check-env:
	@command -v $(QCC) >/dev/null || { echo "qcc not found: source ~/qnx800/qnxsdp-env.sh"; exit 1; }
	@test -f $(MAVLINK)/common/mavlink.h || { echo "run scripts/fetch_mavlink.sh first"; exit 1; }

$(BUILD)/boom: boom/boom.c $(COMMON) $(HDRS) | $(BUILD)
	$(QCC) $(CFLAGS) -o $@ boom/boom.c $(COMMON)

$(BUILD)/spraysched: spraysched/main.c spraysched/plan.c spraysched/core.c spraysched/sched_conf.c \
                     $(COMMON) $(HDRS) | $(BUILD)
	$(QCC) $(CFLAGS) -o $@ spraysched/main.c spraysched/plan.c spraysched/core.c \
	    spraysched/sched_conf.c $(COMMON) -lm

$(BUILD)/bridge: bridge/bridge.c bridge/spot_rx.c bridge/tel_parse.c common/clocksync.c \
                 $(COMMON) $(HDRS) | $(BUILD)
	$(QCC) $(CFLAGS) -I$(MAVLINK) -o $@ bridge/bridge.c bridge/spot_rx.c bridge/tel_parse.c \
	    common/clocksync.c $(COMMON) -lsocket -lm

$(BUILD)/boomctl: tools/boomctl.c $(HDRS) | $(BUILD)
	$(QCC) $(CFLAGS) -o $@ tools/boomctl.c

$(BUILD)/cpuhog: tools/cpuhog.c common/qutil.c $(HDRS) | $(BUILD)
	$(QCC) $(CFLAGS) -o $@ tools/cpuhog.c common/qutil.c

$(BUILD)/spotsup: tools/spotsup.c common/qutil.c $(HDRS) | $(BUILD)
	$(QCC) $(CFLAGS) -o $@ tools/spotsup.c common/qutil.c

$(BUILD):
	mkdir -p $(BUILD)

clean:
	rm -rf $(BUILD)
