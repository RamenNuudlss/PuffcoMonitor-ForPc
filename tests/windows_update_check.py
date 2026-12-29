"""Used by the Windows build: runs the real exe, replaces it while it's running, and checks that
the new copy takes over and the old one is cleaned up.   python windows_update_check.py <exe>"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import updates  # noqa: E402

os.environ["PUFFCO_NO_UPDATE_CHECK"] = "1"


def ping():
    for p in range(8765, 8771):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{p}/api/ping", timeout=1) as r:
                if json.load(r).get("app") == "puffco-monitor":
                    return p
        except OSError:
            pass
    return None


def do(port, action):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/do", data=json.dumps({"a": action}).encode(),
                                 headers={"Content-Type": "application/json", "X-Puffco": "1"})
    try:
        urllib.request.urlopen(req, timeout=5).read()
    except OSError:
        pass                                   # it closed before answering


def wait(what, fn, secs=90):
    end = time.time() + secs
    while time.time() < end:
        got = fn()
        if got:
            print("ok  ", what, flush=True)
            return got
        time.sleep(0.5)
    log = next(iter(folder.glob("*.log")), None)
    print(log.read_text(errors="replace") if log else "no log")
    sys.exit(f"FAIL {what}")


folder = Path(tempfile.mkdtemp())
exe = folder / "Puffco Monitor.exe"
shutil.copy2(sys.argv[1], exe)
subprocess.Popen([str(exe), "--minimized"], cwd=folder)
port = wait("the first copy starts", ping)
marker = folder / "puffco_data.json"

new = Path(f"{exe}.new")
shutil.copy2(sys.argv[1], new)
with open(new, "ab") as f:                     # so the two files can be told apart
    f.write(b"\0" * 16)
size = new.stat().st_size
updates.swap(new, exe)                         # while the first copy is running from it
print("ok   swapped while running", flush=True)
updates.launch(exe, hidden=True)
time.sleep(3)
do(port, "quit")
wait("the first copy closes", lambda: not ping(), 40)
port = wait("the new copy takes over", ping)
wait("the old exe is removed", lambda: not Path(f"{exe}.old").exists(), 40)
assert exe.stat().st_size == size, "the exe on disk isn't the new one"
assert marker.exists(), "the data file is gone"
do(port, "quit")
wait("it quits", lambda: not ping(), 40)
