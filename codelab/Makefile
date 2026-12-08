# The codelab's two programs (codelab/README.md). Needs the QNX SDP 8.0 environment:
#   source ~/qnx800/qnxsdp-env.sh && make -C codelab
CC      = qcc -Vgcc_ntox86_64
CFLAGS  = -std=gnu11 -Wall -Wextra -Werror -O2

all: valve valvectl

valve: valve.c valve.h
	$(CC) $(CFLAGS) -o $@ valve.c

valvectl: valvectl.c valve.h
	$(CC) $(CFLAGS) -o $@ valvectl.c

clean:
	rm -f valve valvectl

.PHONY: all clean
