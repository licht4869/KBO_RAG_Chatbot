"""Windows console launcher: confirm before stopping the isolated server."""

import ctypes
from ctypes import wintypes
import msvcrt
from pathlib import Path
import signal
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parent
PROMPT = "종료하시겠습니까?(Y/N) "


def stop_server(process):
    """Stop only this server's process tree (including venv's Python child)."""
    if process.poll() is not None:
        return
    # Enumerate this launcher's descendants, rather than killing by image name.
    # Toolhelp avoids taskkill's broader process-access requirements.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD), ("usage", wintypes.DWORD),
            ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t),
            ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
            ("parent", wintypes.DWORD), ("priority", wintypes.LONG),
            ("flags", wintypes.DWORD), ("exe", wintypes.WCHAR * 260),
        ]

    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    parents = {}
    try:
        entry = ProcessEntry()
        entry.size = ctypes.sizeof(entry)
        found = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            parents.setdefault(entry.parent, []).append(entry.pid)
            found = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)

    def terminate_children(pid):
        for child in parents.get(pid, []):
            terminate_children(child)
            handle = kernel.OpenProcess(1, False, child)
            if handle:
                try:
                    if not kernel.TerminateProcess(handle, 0):
                        raise ctypes.WinError(ctypes.get_last_error())
                finally:
                    kernel.CloseHandle(handle)

    terminate_children(process.pid)
    if process.poll() is None:
        process.terminate()
    process.wait(timeout=10)


def run_server(command):
    confirming = False
    requested = False
    answer = ""

    def request_confirmation(_signum, _frame):
        nonlocal requested
        requested = True

    previous = signal.signal(signal.SIGINT, request_confirmation)
    # START or an invoking terminal can pass down an "ignore Ctrl+C" flag.
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
    process = None
    try:
        # Windows disables Ctrl+C in a new process group. Keep the console
        # attached so closing the window also closes its server processes.
        # All keyboard input belongs to the launcher.
        process = subprocess.Popen(
            command, cwd=ROOT, stdin=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        while process.poll() is None:
            if requested:
                requested = False
                if not confirming:
                    confirming = True
                    answer = ""
                    print("\n" + PROMPT, end="", flush=True)
            if msvcrt.kbhit():
                key = msvcrt.getwch()
                if key in ("\x00", "\xe0"):
                    msvcrt.getwch()
                elif confirming and key == "\r":
                    print(flush=True)
                    choice = answer.strip().lower()
                    answer = ""
                    if choice not in ("y", "n"):
                        print("Y 또는 N을 입력한 뒤 Enter를 눌러주세요.", flush=True)
                        print(PROMPT, end="", flush=True)
                        continue
                    confirming = False
                    if choice == "y":
                        try:
                            stop_server(process)
                        except RuntimeError as exc:
                            print(exc, flush=True)
                        else:
                            return 0
                    else:
                        print("챗봇 실행을 유지합니다.", flush=True)
                elif confirming and key == "\b":
                    if answer:
                        answer = answer[:-1]
                        print("\b \b", end="", flush=True)
                elif confirming and key.isprintable():
                    answer += key
                    print(key, end="", flush=True)
            time.sleep(0.05)
        return process.returncode
    finally:
        if process is not None:
            stop_server(process)
        signal.signal(signal.SIGINT, previous)


def main():
    ctypes.windll.kernel32.SetConsoleTitleW("KBO AI Chatbot")
    print("KBO AI Chatbot을 시작합니다.", flush=True)
    print("종료하려면 이 창에서 Ctrl+C를 누르고 Y를 입력한 뒤 Enter를 누르세요.", flush=True)
    print("N을 입력한 뒤 Enter를 누르면 챗봇이 계속 실행됩니다.", flush=True)
    try:
        import importlib.util

        if not (ROOT / "app.py").is_file():
            raise RuntimeError("app.py가 없습니다. 프로젝트 폴더를 확인하세요.")
        if importlib.util.find_spec("streamlit") is None:
            raise RuntimeError("Streamlit이 없습니다. README.md의 설치 절차를 확인하세요.")
        code = run_server([
            sys.executable, "-m", "streamlit", "run", str(ROOT / "app.py"),
            "--server.address", "127.0.0.1", "--server.headless", "false",
            "--server.showEmailPrompt", "false", "--browser.gatherUsageStats", "false",
        ])
        if code:
            raise RuntimeError(f"서버가 종료되었습니다. (exit code: {code}) 위 로그를 확인하세요.")
        return code
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"[ERROR] {exc}", flush=True)
        input("Enter를 누르면 창을 닫습니다.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
