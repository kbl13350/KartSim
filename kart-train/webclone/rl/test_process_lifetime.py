"""Process-lifetime cleanup checks."""
import ctypes
import os
import subprocess
import sys
import time
import unittest
from ctypes import wintypes

import process_lifetime


@unittest.skipUnless(os.name == "nt", "Windows job objects only")
class ProcessLifetimeTest(unittest.TestCase):
    def test_future_children_join_kill_on_close_job(self):
        self.assertTrue(process_lifetime.install())
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            self.assertTrue(process_lifetime.contains(child))
        finally:
            child.terminate()
            child.wait(timeout=5)

    def test_parent_exit_reaps_its_process_tree(self):
        self.assertTrue(process_lifetime.install())
        code = f"""
import subprocess, sys, time
sys.path.insert(0, {os.path.dirname(os.path.abspath(__file__))!r})
import process_lifetime
print(process_lifetime.install(), flush=True)
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
print(child.pid, flush=True)
time.sleep(30)
"""
        owner = subprocess.Popen([sys.executable, "-c", code],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        child_pid = None
        try:
            self.assertEqual(owner.stdout.readline().strip(), "True")
            child_pid = int(owner.stdout.readline().strip())
            owner.kill()
            owner.wait(timeout=5)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and self._alive(child_pid):
                time.sleep(.05)
            self.assertFalse(self._alive(child_pid))
        finally:
            if owner.poll() is None:
                owner.kill()
                owner.wait(timeout=5)
            if child_pid is not None and self._alive(child_pid):
                subprocess.run(["taskkill", "/PID", str(child_pid), "/F"],
                               capture_output=True, timeout=5)
            owner.stdout.close()
            owner.stderr.close()

    @staticmethod
    def _alive(pid):
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        process = kernel32.OpenProcess(0x1000, False, pid)
        if not process:
            return False
        try:
            code = wintypes.DWORD()
            return bool(kernel32.GetExitCodeProcess(process, ctypes.byref(code))) \
                and code.value == 259
        finally:
            kernel32.CloseHandle(process)


if __name__ == "__main__":
    unittest.main()
