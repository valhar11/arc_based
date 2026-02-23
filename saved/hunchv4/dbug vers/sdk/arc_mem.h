/**
 * arc_mem SDK - Userspace API for /dev/arc_mem (kernel driver)
 *
 * Requires: arc_mem.ko or arc_mem_stealth.ko loaded, device /dev/arc_mem
 * Compile: -I path/to/sdk
 * Link:    -L path/to/sdk -larc_mem   (or link libarc_mem.a)
 */
#ifndef ARC_MEM_H
#define ARC_MEM_H

#ifdef __cplusplus
extern "C" {
#endif

#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>   /* ssize_t */
#include <sys/ioctl.h>   /* _IOW, _IOWR, _IO (Linux) */

/** Request structure for read/write (kernel ABI) */
struct arc_mem_req {
    uint64_t addr;
    uint64_t buf;   /* userspace buffer address */
    uint32_t len;
    uint32_t _pad;
};

/* -------------------------------------------------------------------------
 * IOCTL definitions (must match kernel module arc_mem.c / arc_mem_stealth.c)
 * ------------------------------------------------------------------------- */
#define ARC_IOC_MAGIC  'A'
#define ARC_SET_PID    _IOW(ARC_IOC_MAGIC, 1, int)
#define ARC_READ_MEM   _IOWR(ARC_IOC_MAGIC, 2, struct arc_mem_req)
#define ARC_WRITE_MEM  _IOW(ARC_IOC_MAGIC, 3, struct arc_mem_req)
#define ARC_UNHIDE     _IO(ARC_IOC_MAGIC, 4)

/** Max single read/write size (driver limit) */
#define ARC_MEM_MAX_RW  (1024 * 1024)

/** Default device path */
#define ARC_MEM_DEVICE  "/dev/arc_mem"

/* -------------------------------------------------------------------------
 * Handle (opaque)
 * ------------------------------------------------------------------------- */
typedef struct arc_mem_handle arc_mem_handle_t;

/**
 * Open the arc_mem device.
 * @param path  Device path (NULL = ARC_MEM_DEVICE)
 * @return      Handle or NULL on error (check errno)
 */
arc_mem_handle_t *arc_mem_open(const char *path);

/**
 * Close handle and free. Safe to call with NULL.
 */
void arc_mem_close(arc_mem_handle_t *h);

/**
 * Set target process by PID. All subsequent read/write apply to this process.
 * @return 0 on success, -1 on error (errno set)
 */
int arc_mem_set_pid(arc_mem_handle_t *h, int pid);

/**
 * Read memory from current target process.
 * @param addr  Virtual address in target
 * @param buf   Buffer to fill
 * @param len   Number of bytes (max ARC_MEM_MAX_RW)
 * @return      Bytes read, or -1 on error (errno set)
 */
ssize_t arc_mem_read(arc_mem_handle_t *h, uint64_t addr, void *buf, size_t len);

/**
 * Write memory in current target process.
 * @param addr  Virtual address in target
 * @param buf   Data to write
 * @param len   Number of bytes (max ARC_MEM_MAX_RW)
 * @return      0 on success, -1 on error (errno set)
 */
int arc_mem_write(arc_mem_handle_t *h, uint64_t addr, const void *buf, size_t len);

/**
 * Unhide kernel module (only for non-stealth build; needed for rmmod).
 * @return 0 on success, -1 on error
 */
int arc_mem_unhide(arc_mem_handle_t *h);

#ifdef __cplusplus
}
#endif

#endif /* ARC_MEM_H */
