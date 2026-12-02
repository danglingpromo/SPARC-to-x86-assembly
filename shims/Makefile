# Build the Sun-libm shim used by `f77port normalize --shims`.
CC      ?= gcc
CFLAGS  ?= -O2 -fPIC -Wall

all: sun_libm_shim.o

sun_libm_shim.o: sun_libm_shim.c
	$(CC) $(CFLAGS) -c $< -o $@

clean:
	rm -f sun_libm_shim.o

.PHONY: all clean