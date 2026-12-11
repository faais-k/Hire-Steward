"""Check cleanup of the subprocess tree the executor actually uses on Windows."""

import ctypes as c
import ctypes.wintypes as w
import os
import subprocess
import sys

import pytest

from backend.app.services.browser_process import fence_browser_process


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object process-tree support")
def test_job_closure_stops_descendants_after_executor_termination():
    script = """
import subprocess, sys, time
sys.stdin.readline()
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], stdout=subprocess.DEVNULL)
print(child.pid, flush=True)
time.sleep(60)
"""
    api = c.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.argtypes, api.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    api.WaitForSingleObject.argtypes, api.WaitForSingleObject.restype = [w.HANDLE, w.DWORD], w.DWORD
    api.CloseHandle.argtypes = [w.HANDLE]
    with subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as executor:
        child = None
        try:
            with fence_browser_process(executor.pid):
                assert executor.stdin and executor.stdout
                executor.stdin.write(b"start\n")
                executor.stdin.flush()
                child = api.OpenProcess(0x00100000, False, int(executor.stdout.readline()))
                assert child and api.WaitForSingleObject(child, 0) == 258
                executor.kill()
                executor.wait(timeout=5)
            assert api.WaitForSingleObject(child, 5000) == 0
        finally:
            if child:
                api.CloseHandle(child)
            if executor.poll() is None:
                executor.kill()
                executor.wait(timeout=5)
