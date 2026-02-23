/*
 * arc_dump.c - Dump process memory via arc_mem driver (no ptrace, EAC-stealth)
 * Usage: sudo ./arc_dump <pid> [output_file]
 * Requires: arc_mem_stealth.ko loaded, /dev/arc_mem
 */

#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/types.h>
#include <inttypes.h>
#include <errno.h>

#define ARC_IOC_MAGIC  'A'
#define ARC_SET_PID    _IOW(ARC_IOC_MAGIC, 1, pid_t)
#define ARC_READ_MEM   _IOWR(ARC_IOC_MAGIC, 2, struct arc_mem_req)

struct arc_mem_req {
    uint64_t addr;
    uint64_t buf;
    uint32_t len;
    uint32_t _pad;
};

#define MAX_CHUNK   (1024 * 1024)   /* 1MB, must match driver */
#define MAGIC       "ARCDUMP1"
#define MAPS_PATH   "/proc/%d/maps"
#define MAPS_LINE_MAX 512

typedef struct {
    uint64_t start;
    uint64_t end;
    int readable;
} vma_t;

static vma_t *vmas;
static int nvmas, vmas_cap;
static int dev_fd = -1;
static pid_t target_pid;

static int add_vma(uint64_t start, uint64_t end, int readable)
{
    if (nvmas >= vmas_cap) {
        vmas_cap = vmas_cap ? vmas_cap * 2 : 64;
        vma_t *n = realloc(vmas, vmas_cap * sizeof(vma_t));
        if (!n) return -1;
        vmas = n;
    }
    vmas[nvmas].start = start;
    vmas[nvmas].end = end;
    vmas[nvmas].readable = readable;
    nvmas++;
    return 0;
}

/* Parse one line of /proc/pid/maps: start-end perms ... */
static int parse_maps_line(const char *line, uint64_t *start, uint64_t *end, int *readable)
{
    unsigned long a, b;
    char perms[8];
    if (sscanf(line, "%lx-%lx %4s", &a, &b, perms) != 3)
        return -1;
    *start = (uint64_t)a;
    *end   = (uint64_t)b;
    *readable = (strchr(perms, 'r') != NULL);
    return 0;
}

static int load_maps(pid_t pid)
{
    char path[64];
    FILE *f;
    char line[MAPS_LINE_MAX];
    uint64_t start, end;
    int readable;

    snprintf(path, sizeof(path), MAPS_PATH, pid);
    f = fopen(path, "r");
    if (!f) {
        perror("fopen maps");
        return -1;
    }
    nvmas = 0;
    while (fgets(line, sizeof(line), f)) {
        if (parse_maps_line(line, &start, &end, &readable) != 0)
            continue;
        if (!readable)
            continue;
        if (add_vma(start, end, 1) != 0) {
            fclose(f);
            return -1;
        }
    }
    fclose(f);
    return 0;
}

static ssize_t read_mem(uint64_t addr, void *buf, size_t len)
{
    struct arc_mem_req req = {
        .addr = addr,
        .buf  = (uint64_t)(uintptr_t)buf,
        .len  = (uint32_t)len,
        ._pad = 0
    };
    int r = ioctl(dev_fd, ARC_READ_MEM, &req);
    if (r < 0)
        return -1;
    return (ssize_t)r;
}

static int dump_region(uint64_t start, uint64_t len, FILE *out)
{
    uint8_t *chunk;
    uint64_t off;
    ssize_t n;

    chunk = malloc(MAX_CHUNK);
    if (!chunk) return -1;

    for (off = 0; off < len; ) {
        size_t to_read = (len - off) > MAX_CHUNK ? MAX_CHUNK : (size_t)(len - off);
        n = read_mem(start + off, chunk, to_read);
        if (n <= 0) {
            /* Region may have been unmapped or no read permission; write zeros */
            n = (ssize_t)to_read;
            memset(chunk, 0, to_read);
        }
        if (fwrite(chunk, 1, (size_t)n, out) != (size_t)n) {
            free(chunk);
            return -1;
        }
        off += (uint64_t)n;
    }
    free(chunk);
    return 0;
}

int main(int argc, char **argv)
{
    char *out_path = NULL;
    FILE *out = NULL;
    uint64_t total_bytes = 0;
    int i;

    if (argc < 2) {
        fprintf(stderr, "Usage: %s <pid> [output_file]\n", argv[0]);
        fprintf(stderr, "  Default output: arc_dump.<pid>.bin\n");
        return 1;
    }
    target_pid = (pid_t)atoi(argv[1]);
    if (target_pid <= 0) {
        fprintf(stderr, "Invalid PID\n");
        return 1;
    }

    if (argc >= 3)
        out_path = argv[2];
    else {
        static char def[64];
        snprintf(def, sizeof(def), "arc_dump.%d.bin", target_pid);
        out_path = def;
    }

    if (load_maps(target_pid) != 0) {
        fprintf(stderr, "Failed to read /proc/%d/maps (process exists?)\n", target_pid);
        return 1;
    }

    dev_fd = open("/dev/arc_mem", O_RDWR);
    if (dev_fd < 0) {
        perror("open /dev/arc_mem");
        fprintf(stderr, "Load the driver: sudo insmod arc_mem_stealth.ko\n");
        return 1;
    }

    if (ioctl(dev_fd, ARC_SET_PID, &target_pid) != 0) {
        perror("ioctl ARC_SET_PID");
        close(dev_fd);
        return 1;
    }

    out = fopen(out_path, "wb");
    if (!out) {
        perror("fopen output");
        close(dev_fd);
        return 1;
    }

    /* Header: magic + number of regions (uint64_t) */
    if (fwrite(MAGIC, 1, 8, out) != 8) goto write_err;
    uint64_t nr = (uint64_t)nvmas;
    if (fwrite(&nr, sizeof(nr), 1, out) != 1) goto write_err;

    for (i = 0; i < nvmas; i++) {
        uint64_t start = vmas[i].start;
        uint64_t len   = vmas[i].end - vmas[i].start;

        if (fwrite(&start, sizeof(start), 1, out) != 1) goto write_err;
        if (fwrite(&len,   sizeof(len),   1, out) != 1) goto write_err;

        if (dump_region(start, len, out) != 0) {
            fprintf(stderr, "Read failed for region 0x%" PRIx64 " len %" PRIu64 "\n", start, len);
            /* Continue with next region */
        }
        total_bytes += len;
        fprintf(stderr, "\rDumped %d/%d regions (~%.1f GiB) ...", i + 1, nvmas, total_bytes / (1024.0*1024*1024));
    }
    fprintf(stderr, "\nDone. Total ~%.1f GiB -> %s\n", total_bytes / (1024.0*1024*1024), out_path);

    free(vmas);
    fclose(out);
    close(dev_fd);
    return 0;

write_err:
    perror("fwrite");
    free(vmas);
    if (out) fclose(out);
    close(dev_fd);
    return 1;
}
