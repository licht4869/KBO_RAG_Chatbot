"""Local smoke check for the repaired Windows entry points (no API calls)."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from chatbot_launcher import stop_server


def healthy(port):
    try:
        with urlopen(f'http://127.0.0.1:{port}/_stcore/health', timeout=1) as response:
            return response.status == 200
    except OSError:
        return False


def wait_ready(port, process=None):
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        if healthy(port):
            with urlopen(f'http://127.0.0.1:{port}/', timeout=3) as response:
                assert response.status == 200
            return
        if process is not None and process.poll() is not None:
            raise RuntimeError('Entry point exited before server startup')
        time.sleep(0.2)
    raise RuntimeError(f'Server on port {port} did not start')


report = {'date': '2026-10-23', 'api_calls': False}
# Reproduce the original moved-folder configuration, then verify repair + idempotence.
config_path = ROOT / '.venv/pyvenv.cfg'
original = config_path.read_bytes()
try:
    config = original.decode('utf-8')
    old_home = r'C:\Users\SSAFY\Desktop\streamlit_lab\.tools\python\cpython-3.11.9-windows-x86_64-none'
    moved = '\n'.join('home = ' + old_home if line.startswith('home = ') else line for line in config.split('\n'))
    config_path.write_bytes(moved.encode('utf-8'))
    command = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(ROOT / 'scripts/prepare_chatbot_environment.ps1')]
    first = subprocess.run(command, capture_output=True, check=True)
    assert config_path.read_bytes() == original
    second = subprocess.run(command, capture_output=True, check=True)
    assert config_path.read_bytes() == original
    assert b'Updated the moved project' in first.stdout
    assert b'Updated the moved project' not in second.stdout
    report['moved_environment_repair'] = 'passed'
    report['second_run_unchanged'] = True
finally:
    config_path.write_bytes(original)

with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
startup = subprocess.STARTUPINFO()
startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
startup.wShowWindow = 0
process = subprocess.Popen(
    ['cmd.exe', '/d', '/k', str(ROOT / 'start_chatbot.bat')], cwd=ROOT,
    creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup,
    env={**os.environ, 'STREAMLIT_SERVER_PORT': str(port)},
)
try:
    wait_ready(port, process)
    report['batch'] = {'health': 200, 'page': 200, 'port': port}
finally:
    stop_server(process)
assert not healthy(port)
report['batch_test_processes_stopped'] = True

assert not healthy(8501), 'Port 8501 is already occupied; do not confuse it with this launch.'
os.environ['STREAMLIT_SERVER_PORT'] = '8501'
os.startfile(str(ROOT / 'KBO Chatbot.lnk'))
wait_ready(8501)
report['shortcut'] = {'health': 200, 'page': 200, 'port': 8501, 'left_running_for_user': True}
(ROOT / 'verification/launcher_repair_check.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
print(json.dumps(report, indent=2), flush=True)
