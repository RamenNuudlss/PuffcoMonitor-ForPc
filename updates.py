"""Is there a newer Puffco Monitor, and swapping it in.

Asks GitHub for the latest release when the app starts and once a day after that. Nothing is
downloaded until you press Update: then PuffcoMonitor.exe is downloaded from this project's own
release, checked against the size and SHA-256 GitHub lists for it, and put in place of the
running exe. Your data sits next to the exe and isn't touched. The old exe is kept as
"<name>.old" until the new one has started, and goes back if anything fails.
Turn the check off in Settings, or with the environment variable PUFFCO_NO_UPDATE_CHECK.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = "RamenNuudlss/PuffcoMonitor-ForPc"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/".lower()
ASSET = "puffcomonitor.exe"


def parse(version):
    """"v2.4" -> (2, 4, 0); None for anything that isn't a plain release number."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", str(version or "").strip())
    return tuple(int(x or 0) for x in m.groups()) if m else None


def newer(latest, current):
    a, b = parse(latest), parse(current)
    return bool(a and b and a > b)


def _asset(data):
    for a in data.get("assets") or []:
        url, size = str(a.get("browser_download_url") or ""), a.get("size")
        m = re.fullmatch(r"sha256:([0-9a-f]{64})", str(a.get("digest") or "").lower())
        if str(a.get("name") or "").lower() == ASSET and url.lower().startswith(DOWNLOADS) and m \
                and isinstance(size, int) and size > 0:
            return {"url": url, "size": size, "sha256": m.group(1)}
    return None


def check(current, timeout=8.0, fetch=None):
    """{"version", "url", "asset"} if a newer release is out, None if this is the latest.
    "asset" is None when the release has no exe this copy can verify. Raises if GitHub
    can't be reached."""
    if fetch is None:
        req = urllib.request.Request(LATEST, headers={"Accept": "application/vnd.github+json",
                                                      "User-Agent": f"PuffcoMonitor/{current}"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    else:
        data = fetch()
    tag = str(data.get("tag_name") or "")
    if data.get("draft") or data.get("prerelease") or not newer(tag, current):
        return None
    url = str(data.get("html_url") or "")
    if not url.startswith(f"https://github.com/{REPO}/"):
        url = RELEASES_PAGE
    return {"version": tag.lstrip("v"), "url": url, "asset": _asset(data)}


def can_install():
    """Only the Windows exe replaces itself; from source, use git pull."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def download(asset, exe, progress=None, opener=None):
    """Download the new exe next to the current one and check it. Returns its path."""
    part = Path(f"{exe}.new")
    if opener is None:
        req = urllib.request.Request(asset["url"], headers={"User-Agent": "PuffcoMonitor"})
        opener = lambda: urllib.request.urlopen(req, timeout=30)   # noqa: E731
    h, got = hashlib.sha256(), 0
    try:
        with opener() as r, open(part, "wb") as out:
            while chunk := r.read(1 << 18):
                got += len(chunk)
                if got > asset["size"]:
                    raise RuntimeError("The download is bigger than GitHub said it would be.")
                h.update(chunk)
                out.write(chunk)
                if progress:
                    progress(got / asset["size"])
        if got != asset["size"]:
            raise RuntimeError("The download stopped before it finished. Try again.")
        if h.hexdigest() != asset["sha256"]:
            raise RuntimeError("The download doesn't match the checksum GitHub lists for it.")
        return part
    except PermissionError:
        raise RuntimeError("Puffco Monitor can't write to its own folder. Move it somewhere like Documents, "
                           "or download the update from GitHub.") from None
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def swap(new, exe):
    """Put the new exe in place of the running one. Windows won't overwrite a running exe but
    does let you rename it."""
    exe, old = Path(exe), Path(f"{exe}.old")
    old.unlink(missing_ok=True)
    os.replace(exe, old)
    try:
        os.replace(new, exe)
    except OSError:
        os.replace(old, exe)
        raise


def unswap(exe):
    old = Path(f"{exe}.old")
    if old.exists():
        os.replace(old, exe)


def launch(exe, hidden=False):
    """Start the new exe. It waits for this one to close (see --updated in main)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"     # it must unpack its own files, not reuse ours
    subprocess.Popen([str(exe), "--updated"] + (["--minimized"] if hidden else []), env=env, close_fds=True,
                     cwd=str(Path(exe).parent), creationflags=0x00000008 if sys.platform == "win32" else 0)


def cleanup(exe, tries=20, wait=0.5):
    """Remove what the last update left behind."""
    for f in (Path(f"{exe}.old"), Path(f"{exe}.new")):
        for _ in range(tries):
            try:
                f.unlink(missing_ok=True)
                break
            except OSError:                        # the old copy is still closing
                time.sleep(wait)
