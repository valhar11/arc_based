#!/usr/bin/env python3
"""
Bridge TCP for Cheat Engine (or any client) to use arc_mem driver.
Allows: set PID, read memory, write memory, get maps, full dump.

Usage: sudo python3 arc_ce_bridge.py [host] [port]
Default: 127.0.0.1 31337
"""
import socket
import sys
import os
import struct
import re

# Use existing client for /dev/arc_mem
from arc_mem_client import ArcMemClient

MAX_READ = 1024 * 1024  # 1 MB, match driver
DUMP_CHUNK = 1024 * 1024
MAGIC = b"ARCDUMP1"


def get_maps(pid):
    """Parse /proc/pid/maps, return list of (start, end) for readable regions."""
    path = f"/proc/{pid}/maps"
    if not os.path.exists(path):
        return None
    regions = []
    with open(path, "r") as f:
        for line in f:
            # format: start-end perms ...
            m = re.match(r"([0-9a-f]+)-([0-9a-f]+)\s+([r-])", line)
            if not m or "r" not in m.group(3):
                continue
            start = int(m.group(1), 16)
            end = int(m.group(2), 16)
            regions.append((start, end))
    return regions


def do_dump(client, pid, out_path):
    """Dump process memory to file (same logic as arc_dump)."""
    if not client.set_target(pid):
        return False
    regions = get_maps(pid)
    if not regions:
        return False
    try:
        with open(out_path, "wb") as out:
            out.write(MAGIC)
            nr = len(regions)
            out.write(struct.pack("<Q", nr))
            total = 0
            chunk_buf = bytearray(min(DUMP_CHUNK, MAX_READ))
            for start, end in regions:
                length = end - start
                out.write(struct.pack("<Q", start))
                out.write(struct.pack("<Q", length))
                offset = 0
                while offset < length:
                    to_read = min(length - offset, len(chunk_buf))
                    data = client.read_memory(start + offset, to_read)
                    if not data or len(data) < to_read:
                        data = (data or b"") + b"\x00" * (to_read - len(data or b""))
                    out.write(data[:to_read])
                    offset += to_read
                total += length
        return True
    except Exception:
        return False


def handle_client(conn, client):
    buf = b""
    pending_binary = None  # (n_bytes, addr, length) for WRITE

    while True:
        try:
            data = conn.recv(4096)
            if not data:
                break
            buf += data

            # Consume pending binary payload (WRITE)
            if pending_binary is not None:
                n_want, addr, length = pending_binary
                if len(buf) < n_want:
                    continue
                payload = buf[:n_want]
                buf = buf[n_want:]
                pending_binary = None
                if client.write_memory(addr, payload):
                    conn.sendall(b"OK\n")
                else:
                    conn.sendall(b"ERR\n")
                continue

            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                line = line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                parts = line.split(None, 1)
                cmd = parts[0].upper()
                arg = parts[1].strip() if len(parts) > 1 else ""

                if cmd == "PID":
                    try:
                        pid = int(arg)
                        if client.set_target(pid):
                            conn.sendall(b"OK\n")
                        else:
                            conn.sendall(b"ERR\n")
                    except ValueError:
                        conn.sendall(b"ERR\n")

                elif cmd == "READ":
                    try:
                        addr_s, len_s = arg.split()
                        addr = int(addr_s, 0)
                        length = int(len_s, 0)
                        if length <= 0 or length > MAX_READ:
                            conn.sendall(b"ERR\n")
                            continue
                        data = client.read_memory(addr, length)
                        if data is None:
                            conn.sendall(b"ERR\n")
                        else:
                            conn.sendall(b"OK %d\n" % len(data))
                            conn.sendall(data)
                    except Exception:
                        conn.sendall(b"ERR\n")

                elif cmd == "WRITE":
                    try:
                        addr_s, len_s = arg.split()
                        addr = int(addr_s, 0)
                        length = int(len_s, 0)
                        if length <= 0 or length > MAX_READ:
                            conn.sendall(b"ERR\n")
                            continue
                        pending_binary = (length, addr, length)
                    except Exception:
                        conn.sendall(b"ERR\n")

                elif cmd == "MAPS":
                    pid = client.pid
                    if not pid:
                        conn.sendall(b"ERR\n")
                        continue
                    regions = get_maps(pid)
                    if regions is None:
                        conn.sendall(b"ERR\n")
                    else:
                        conn.sendall(b"OK %d\n" % len(regions))
                        for start, end in regions:
                            conn.sendall(("%x %x\n" % (start, end)).encode())

                elif cmd == "DUMP":
                    path = arg or "/tmp/arc_ce_dump.bin"
                    pid = client.pid
                    if not pid:
                        conn.sendall(b"ERR\n")
                        continue
                    if do_dump(client, pid, path):
                        conn.sendall(("OK %s\n" % path).encode())
                    else:
                        conn.sendall(b"ERR\n")

                elif cmd == "PING":
                    conn.sendall(b"OK\n")

                elif cmd == "QUIT":
                    return

                else:
                    conn.sendall(b"ERR\n")
        except (BrokenPipeError, ConnectionResetError):
            break
        except Exception:
            conn.sendall(b"ERR\n")
            break


def main():
    host = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
    port = int(sys.argv[2], 0) if len(sys.argv) > 2 else 31337

    if not os.path.exists("/dev/arc_mem"):
        print("[-] /dev/arc_mem not found. Load: sudo insmod arc_mem_stealth.ko", file=sys.stderr)
        sys.exit(1)

    client = ArcMemClient()
    if not client.ping():
        print("[-] Cannot open /dev/arc_mem (need root?)", file=sys.stderr)
        sys.exit(1)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.listen(5)
    print("[+] arc_ce_bridge listening on %s:%d (driver ready)" % (host, port), file=sys.stderr)

    while True:
        conn, _ = sock.accept()
        handle_client(conn, client)
        conn.close()


if __name__ == "__main__":
    main()
