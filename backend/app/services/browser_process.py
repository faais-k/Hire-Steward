"""Contain a browser executor and its descendants on Windows."""

from collections.abc import Iterator
from contextlib import contextmanager
import os


@contextmanager
def fence_browser_process(pid: int) -> Iterator[None]:
    if os.name != "nt":
        yield
        return

    import ctypes as c
    import ctypes.wintypes as w

    class BasicLimits(c.Structure):
        _fields_ = [
            ("process_time", c.c_longlong), ("job_time", c.c_longlong), ("flags", w.DWORD),
            ("min_ws", c.c_size_t), ("max_ws", c.c_size_t), ("active", w.DWORD),
            ("affinity", c.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD),
        ]

    class ExtendedLimits(c.Structure):
        _fields_ = [
            ("basic", BasicLimits), ("io_counts", c.c_ulonglong * 6), ("process_memory", c.c_size_t),
            ("job_memory", c.c_size_t), ("peak_process", c.c_size_t), ("peak_job", c.c_size_t),
        ]

    api = c.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.argtypes, api.CreateJobObjectW.restype = [c.c_void_p, w.LPCWSTR], w.HANDLE
    api.SetInformationJobObject.argtypes = [w.HANDLE, w.INT, c.c_void_p, w.DWORD]
    api.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    api.OpenProcess.argtypes, api.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    api.CloseHandle.argtypes = [w.HANDLE]
    limits = ExtendedLimits()
    limits.basic.flags = 0x2000 | 0x0200  # Kill on job close and cap total committed job memory.
    limits.job_memory = 1024 * 1024 * 1024
    job = api.CreateJobObjectW(None, None)
    if not job:
        raise c.WinError(c.get_last_error())
    try:
        process = api.OpenProcess(0x0100 | 0x0001, False, pid)  # Set quota and terminate.
        if not process:
            raise c.WinError(c.get_last_error())
        try:
            if not (api.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits))
                    and api.AssignProcessToJobObject(job, process)):
                raise c.WinError(c.get_last_error())
        finally:
            api.CloseHandle(process)
        yield
    finally:
        api.CloseHandle(job)
