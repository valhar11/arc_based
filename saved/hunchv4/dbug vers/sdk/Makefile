# arc_mem SDK - userspace library
# Build: make [all|static|shared|clean]
# Use:   -I path/to/sdk  and  -larc_mem -L path/to/sdk

CC     ?= gcc
CFLAGS ?= -O2 -Wall -Wextra -fPIC
DESTDIR ?=
PREFIX  ?= /usr/local
LIBDIR  ?= $(PREFIX)/lib
INCDIR  ?= $(PREFIX)/include

LIBNAME = arc_mem
STATIC  = lib$(LIBNAME).a
SHARED  = lib$(LIBNAME).so

EXAMPLE = example

.PHONY: all static shared example clean install

all: static shared

static: $(STATIC)

shared: $(SHARED)

arc_mem.o: arc_mem.c arc_mem.h
	$(CC) $(CFLAGS) -c -o $@ arc_mem.c

$(STATIC): arc_mem.o
	$(AR) rcs $@ $^

$(SHARED): arc_mem.o
	$(CC) -shared -o $@ $^

example: arc_mem.o example.c
	$(CC) $(CFLAGS) -o $(EXAMPLE) example.c arc_mem.o -I.

install: static shared
	install -d $(DESTDIR)$(INCDIR) $(DESTDIR)$(LIBDIR)
	install -m 644 arc_mem.h $(DESTDIR)$(INCDIR)/
	install -m 644 $(STATIC) $(DESTDIR)$(LIBDIR)/
	install -m 755 $(SHARED) $(DESTDIR)$(LIBDIR)/

clean:
	rm -f arc_mem.o $(STATIC) $(SHARED)
