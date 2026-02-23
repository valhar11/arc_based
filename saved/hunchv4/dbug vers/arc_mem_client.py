#!/usr/bin/env python3
"""
Client for arc_mem kernel module (IOCTL based)
Compatible with mem_server.py interface

Drop-in replacement for kernel_client.KernelClient
"""
import os
import struct
import fcntl
import ctypes


# IOCTL Command Construction (Linux specific)
def _IOC(dir, type, nr, size):
    return (dir << 30) | (size << 16) | (ord(type) << 8) | nr

_IOC_WRITE = 1
_IOC_READ = 2

def _IOW(type, nr, size):
    return _IOC(_IOC_WRITE, type, nr, size)

def _IOWR(type, nr, size):
    return _IOC(_IOC_READ | _IOC_WRITE, type, nr, size)

def _IO(type, nr):
    return _IOC(0, type, nr, 0)


# IOCTL Commands (must match arc_mem.c)
ARC_SET_PID   = _IOW('A', 1, 4)      # pid_t = 4 bytes
ARC_READ_MEM  = _IOWR('A', 2, 24)    # struct arc_mem_req = 24 bytes
ARC_WRITE_MEM = _IOW('A', 3, 24)
ARC_UNHIDE    = _IO('A', 4)


class ArcMemClient:
    """
    Memory reader using arc_mem kernel module.

    Interface compatible with KernelClient for use with mem_server.py:
    - ping() -> bool
    - set_target(pid) -> bool
    - read_memory(addr, size) -> bytes or None
    """

    def __init__(self, device="/dev/arc_mem"):
        self.device = device
        self.fd = None
        self.pid = 0

    def _open(self):
        """Open device if not already open"""
        if self.fd is None:
            try:
                self.fd = os.open(self.device, os.O_RDWR)
                return True
            except OSError:
                return False
        return True

    def close(self):
        """Close device handle"""
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def ping(self):
        """Check if device exists and is accessible"""
        if not os.path.exists(self.device):
            return False
        return self._open()

    def set_target(self, pid):
        """Set target process PID"""
        if not self._open():
            return False
        try:
            buf = struct.pack("i", pid)
            fcntl.ioctl(self.fd, ARC_SET_PID, buf)
            self.pid = pid
            return True
        except Exception:
            return False

    def read_memory(self, addr, size):
        """
        Read memory from target process.

        Args:
            addr: Virtual address in target process
            size: Number of bytes to read

        Returns:
            bytes on success, None on failure
        """
        if self.fd is None and not self._open():
            return None

        try:
            # Create buffer for data
            buf = ctypes.create_string_buffer(size)
            buf_addr = ctypes.addressof(buf)

            # Pack request: addr(8) + buf(8) + len(4) + pad(4) = 24 bytes
            req = struct.pack("QQI4x", addr, buf_addr, size)

            fcntl.ioctl(self.fd, ARC_READ_MEM, req)

            # Return raw bytes
            return buf.raw
        except Exception:
            return None

    def write_memory(self, addr, data):
        """
        Write memory to target process.

        Args:
            addr: Virtual address in target process
            data: bytes to write

        Returns:
            True on success, False on failure
        """
        if self.fd is None and not self._open():
            return False

        try:
            size = len(data)
            buf = ctypes.create_string_buffer(data, size)
            buf_addr = ctypes.addressof(buf)

            # Pack request: addr(8) + buf(8) + len(4) + pad(4) = 24 bytes
            req = struct.pack("QQI4x", addr, buf_addr, size)

            fcntl.ioctl(self.fd, ARC_WRITE_MEM, req)
            return True
        except Exception:
            return False

    def unhide(self):
        """Unhide kernel module (needed for rmmod)"""
        if self.fd is None and not self._open():
            return False
        try:
            fcntl.ioctl(self.fd, ARC_UNHIDE)
            return True
        except Exception:
            return False


# Quick test when run directly
if __name__ == "__main__":
    print("=== arc_mem_client Test ===")

    client = ArcMemClient()

    if not client.ping():
        print("[-] /dev/arc_mem not available. Load module with: sudo insmod arc_mem.ko")
        exit(1)

    print("[+] Device opened successfully")

    # Test with own PID
    pid = os.getpid()
    if client.set_target(pid):
        print(f"[+] Target PID set to {pid}")
    else:
        print("[-] Failed to set target PID")
        exit(1)

    # Read own memory (stack variable)
    test_val = 0xCAFEBABE12345678
    test_ptr = ctypes.pointer(ctypes.c_uint64(test_val))
    test_addr = ctypes.addressof(test_ptr.contents)

    data = client.read_memory(test_addr, 8)
    if data:
        read_val = struct.unpack("<Q", data)[0]
        print(f"[+] Read value: 0x{read_val:016x}")
        if read_val == test_val:
            print("[+] Value matches! Memory read works.")
        else:
            print(f"[-] Mismatch! Expected 0x{test_val:016x}")
    else:
        print("[-] Failed to read memory")

    client.close()
    print("[+] Test complete")
