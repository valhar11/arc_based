/**
 * arc_mem SDK - Userspace library for /dev/arc_mem
 */
#define _GNU_SOURCE
#include "arc_mem.h"
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/ioctl.h>

struct arc_mem_handle {
    int fd;
};

arc_mem_handle_t *arc_mem_open(const char *path)
{
    const char *dev = path ? path : ARC_MEM_DEVICE;
    int fd = open(dev, O_RDWR);
    if (fd < 0)
        return NULL;
    arc_mem_handle_t *h = malloc(sizeof(*h));
    if (!h) {
        close(fd);
        return NULL;
    }
    h->fd = fd;
    return h;
}

void arc_mem_close(arc_mem_handle_t *h)
{
    if (!h)
        return;
    if (h->fd >= 0)
        close(h->fd);
    free(h);
}

int arc_mem_set_pid(arc_mem_handle_t *h, int pid)
{
    if (!h || h->fd < 0) {
        errno = EINVAL;
        return -1;
    }
    if (ioctl(h->fd, ARC_SET_PID, &pid) != 0)
        return -1;
    return 0;
}

ssize_t arc_mem_read(arc_mem_handle_t *h, uint64_t addr, void *buf, size_t len)
{
    if (!h || h->fd < 0 || !buf) {
        errno = EINVAL;
        return -1;
    }
    if (len > ARC_MEM_MAX_RW)
        len = ARC_MEM_MAX_RW;
    struct arc_mem_req req = {
        .addr = addr,
        .buf  = (uint64_t)(uintptr_t)buf,
        .len  = (uint32_t)len,
        ._pad = 0
    };
    int r = ioctl(h->fd, ARC_READ_MEM, &req);
    if (r < 0)
        return -1;
    return (ssize_t)r;
}

int arc_mem_write(arc_mem_handle_t *h, uint64_t addr, const void *buf, size_t len)
{
    if (!h || h->fd < 0 || !buf) {
        errno = EINVAL;
        return -1;
    }
    if (len > ARC_MEM_MAX_RW)
        len = ARC_MEM_MAX_RW;
    struct arc_mem_req req = {
        .addr = addr,
        .buf  = (uint64_t)(uintptr_t)buf,
        .len  = (uint32_t)len,
        ._pad = 0
    };
    if (ioctl(h->fd, ARC_WRITE_MEM, &req) != 0)
        return -1;
    return 0;
}

int arc_mem_unhide(arc_mem_handle_t *h)
{
    if (!h || h->fd < 0) {
        errno = EINVAL;
        return -1;
    }
    if (ioctl(h->fd, ARC_UNHIDE, 0) != 0)
        return -1;
    return 0;
}
