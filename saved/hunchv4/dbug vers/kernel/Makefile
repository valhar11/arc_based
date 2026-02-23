# arc_mem kernel module Makefile
# Build one module at a time (kernel does not allow multiple external modules in one M= invocation)
# M_DIR: use when path has spaces (e.g. start.sh passes M_DIR=/tmp/hunchv4_kernel_build)

KDIR ?= /lib/modules/$(shell uname -r)/build
PWD := $(shell pwd)
M_DIR ?= $(PWD)
# Default: gcc + ld (matches most distro kernels). Override with: make CC=clang LLVM=1
CC ?= gcc
LLVM ?= 0
LD ?= ld

# Userspace dumper (uses arc_mem driver - no ptrace)
arc_dump: arc_dump.c
	$(CC) -O2 -Wall -o arc_dump arc_dump.c

all: arc_mem.ko mouse_hook.ko arc_mem_stealth.ko mouse_hook_stealth.ko arc_dump

arc_mem.ko: arc_mem.c
	$(MAKE) -C $(KDIR) M="$(M_DIR)" CC=$(CC) LLVM=$(LLVM) LD=$(LD) modules obj-m=arc_mem.o

mouse_hook.ko: mouse_hook.c
	$(MAKE) -C $(KDIR) M="$(M_DIR)" CC=$(CC) LLVM=$(LLVM) LD=$(LD) modules obj-m=mouse_hook.o

arc_mem_stealth.ko: arc_mem_stealth.c
	$(MAKE) -C $(KDIR) M="$(M_DIR)" CC=$(CC) LLVM=$(LLVM) LD=$(LD) modules obj-m=arc_mem_stealth.o

mouse_hook_stealth.ko: mouse_hook_stealth.c
	$(MAKE) -C $(KDIR) M="$(M_DIR)" CC=$(CC) LLVM=$(LLVM) LD=$(LD) modules obj-m=mouse_hook_stealth.o

clean:
	$(MAKE) -C $(KDIR) M="$(M_DIR)" clean
	rm -f *.o *.ko *.mod.c *.symvers *.order .*.cmd arc_dump

load:
	sudo insmod arc_mem.ko

unload:
	sudo rmmod arc_mem 2>/dev/null || true

reload: unload load

.PHONY: all clean load unload reload
