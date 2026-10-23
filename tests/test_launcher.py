"""Exercise the real Windows console signal and keyboard input path."""

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest


ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows console integration")


class KeyEvent(ctypes.Structure):
    _fields_ = [("down", wintypes.BOOL), ("repeat", wintypes.WORD),
                ("vk", wintypes.WORD), ("scan", wintypes.WORD),
                ("char", wintypes.WCHAR), ("state", wintypes.DWORD)]


class EventUnion(ctypes.Union):
    _fields_ = [("key", KeyEvent), ("padding", ctypes.c_byte * 16)]


class InputRecord(ctypes.Structure):
    _fields_ = [("kind", wintypes.WORD), ("event", EventUnion)]


def eventually(check, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.1)
    raise AssertionError("Timed out waiting for launcher state")


@pytest.mark.parametrize("answers", [("n", "y"), ("N", "Y")])
def test_real_ctrl_c_preserves_server_until_yes(tmp_path, answers):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    log_path = tmp_path / "console.log"
    runner = tmp_path / "runner.py"
    # Real Streamlit health endpoint, no API calls or browser windows.
    runner.write_text(
        "import sys, os\n"
        "console_input = open('CONIN$', 'r')\n"
        "os.dup2(console_input.fileno(), 0)\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "from chatbot_launcher import run_server\n"
        f"raise SystemExit(run_server({[sys.executable, '-m', 'streamlit', 'run', str(ROOT / 'app.py'), '--server.headless', 'true', '--server.address', '127.0.0.1', '--server.port', str(port), '--browser.gatherUsageStats', 'false']!r}))\n",
        encoding="utf-8",
    )
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                   wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.WriteConsoleInputW.argtypes = [wintypes.HANDLE, ctypes.POINTER(InputRecord),
                                         wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-u", str(runner)], stdout=log, stderr=log,
            creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup,
            env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
        )
        handle = None
        try:
            def healthy():
                try:
                    with urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=1) as response:
                        return response.status == 200
                except OSError:
                    return False

            eventually(healthy)
            # This pytest worker has no interactive console; attach to the test window.
            kernel.FreeConsole()
            assert kernel.AttachConsole(process.pid)
            assert kernel.SetConsoleCtrlHandler(None, True)
            handle = kernel.CreateFileW("CONIN$", 0xC0000000, 3, None, 3, 0, None)
            assert handle != wintypes.HANDLE(-1).value

            def interrupt(count):
                assert kernel.GenerateConsoleCtrlEvent(0, 0)
                eventually(lambda: log_path.read_text(encoding="utf-8").count("종료하시겠습니까?(Y/N)") == count)

            def type_key(char):
                record = InputRecord()
                record.kind = 1
                record.event.key = KeyEvent(True, 1, ord(char.upper()), 0, char, 0)
                written = wintypes.DWORD()
                assert kernel.WriteConsoleInputW(handle, ctypes.byref(record), 1, ctypes.byref(written))

            interrupt(1)
            assert healthy(), "Server must remain healthy even before answering"
            # Empty and invalid lines must ask again without changing the server.
            type_key("\r")
            eventually(lambda: log_path.read_text(encoding="utf-8").count("종료하시겠습니까?(Y/N)") == 2)
            for char in "yn\r":
                type_key(char)
            eventually(lambda: log_path.read_text(encoding="utf-8").count("종료하시겠습니까?(Y/N)") == 3)
            # A typo can be corrected with Backspace before submitting.
            type_key("x")
            type_key("\b")
            type_key(answers[0])
            eventually(lambda: log_path.read_text(encoding="utf-8").endswith(answers[0]))
            time.sleep(0.2)
            assert "챗봇 실행을 유지합니다." not in log_path.read_text(encoding="utf-8")
            assert healthy(), "N alone must wait for Enter"
            type_key("\r")
            eventually(lambda: "챗봇 실행을 유지합니다." in log_path.read_text(encoding="utf-8"))
            assert process.poll() is None
            assert healthy(), "N must preserve the same running server"
            interrupt(4)
            type_key(answers[1])
            eventually(lambda: log_path.read_text(encoding="utf-8").endswith(answers[1]))
            time.sleep(0.2)
            assert process.poll() is None
            assert healthy(), "Y alone must wait for Enter"
            type_key("\r")
            assert process.wait(timeout=15) == 0
            eventually(lambda: not healthy(), timeout=10)
        finally:
            if handle is not None:
                kernel.CloseHandle(handle)
            kernel.FreeConsole()
            if process.poll() is None:
                from chatbot_launcher import stop_server
                stop_server(process)
