"""Holds a device in one of the ways a program can, and writes its PID to /tmp/held-<name>-<how>."""

import array
import ctypes
import getpass
import mmap
import os
import signal
import socket
import sys
import threading
import time

how, path = sys.argv[1:3]
name = sys.argv[3] if len(sys.argv) > 3 else getpass.getuser()
keep = []


def ready():
    target = f"/tmp/held-{name}-{how}"
    with open(target + ".new", "w") as file:
        file.write(str(os.getpid()))
    os.chmod(target + ".new", 0o644)
    os.replace(target + ".new", target)


def own_table():
    ctypes.CDLL(None).unshare(0x400)  # CLONE_FILES: the main thread does not have this descriptor.
    keep.append(os.open(path, os.O_RDWR))
    ready()
    time.sleep(3000)


if how == "thread":
    threading.Thread(target=own_table, daemon=True).start()
    time.sleep(3000)
if how != "idle":
    device = os.open(path, os.O_RDWR)
if how == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
elif how == "mapped":
    # Not mmap.mmap(), which keeps a copy of the descriptor.
    call = ctypes.CDLL(None, use_errno=True).mmap
    call.restype, call.argtypes = (
        ctypes.c_void_p,
        [ctypes.c_void_p, ctypes.c_size_t, *[ctypes.c_int] * 3, ctypes.c_long],
    )
    if call(None, 4096, mmap.PROT_READ | mmap.PROT_WRITE, mmap.MAP_PRIVATE, device, 0) == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_errno(), "mmap")
    os.close(device)
elif how == "queued":  # Sent to itself and not received: in no descriptor table.
    left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    left.sendmsg([b"x"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [device]))])
    os.close(device)
elif how == "runner":  # Never the same process for long.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGCHLD, signal.SIG_IGN)
    ready()
    while True:
        if os.fork():
            os._exit(0)
        time.sleep(0.005)
ready()
time.sleep(3000)
