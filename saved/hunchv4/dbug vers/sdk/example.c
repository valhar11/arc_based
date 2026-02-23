/**
 * Example: open device, set target PID, read first bytes of target.
 * Build: gcc -o example example.c arc_mem.c -I.
 * Run:   sudo ./example <pid>
 */
#include "arc_mem.h"
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "Usage: %s <pid>\n", argv[0]);
        return 1;
    }
    int pid = atoi(argv[1]);
    if (pid <= 0) {
        fprintf(stderr, "Invalid PID\n");
        return 1;
    }

    arc_mem_handle_t *h = arc_mem_open(NULL);
    if (!h) {
        perror("arc_mem_open");
        return 1;
    }

    if (arc_mem_set_pid(h, pid) != 0) {
        perror("arc_mem_set_pid");
        arc_mem_close(h);
        return 1;
    }

    /* Read first 64 bytes at typical exe base (adjust for your target) */
    unsigned char buf[64];
    ssize_t n = arc_mem_read(h, 0x140000000, buf, sizeof(buf));
    if (n < 0) {
        perror("arc_mem_read");
        arc_mem_close(h);
        return 1;
    }

    printf("Read %zd bytes at 0x140000000:\n", n);
    for (ssize_t i = 0; i < n; i++) {
        printf("%02x ", buf[i]);
        if ((i + 1) % 16 == 0) printf("\n");
    }
    if (n % 16) printf("\n");

    arc_mem_close(h);
    return 0;
}
