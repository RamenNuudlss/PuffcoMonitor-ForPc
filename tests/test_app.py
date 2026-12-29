"""python -m pytest   (needs: pytest pillow numpy; Bluetooth and a window aren't used)"""
import hashlib
import io
import json
import shutil
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import updates  # noqa: E402

BODY = b"MZ new exe" * 1000
SHA = hashlib.sha256(BODY).hexdigest()


def release(tag="v9.1.0", **asset):
    a = dict({"name": "PuffcoMonitor.exe", "size": len(BODY), "digest": "sha256:" + SHA,
              "browser_download_url": f"https://github.com/{updates.REPO}/releases/download/{tag}/PuffcoMonitor.exe"}, **asset)
    return {"tag_name": tag, "html_url": f"https://github.com/{updates.REPO}/releases/tag/{tag}", "assets": [a]}


@pytest.mark.parametrize("a,b,want", [("v2.4", "2.3.1", True), ("v2.4.0", "2.4", False), ("2.3.9", "2.4.0", False),
                                      ("v2.10", "2.9.9", True), ("nightly", "2.4.0", False), ("", "2.4.0", False)])
def test_newer(a, b, want):
    assert updates.newer(a, b) is want


def test_check():
    u = updates.check("2.4.0", fetch=release)
    assert u["version"] == "9.1.0" and u["asset"]["sha256"] == SHA
    assert updates.check("9.1.0", fetch=release) is None
    assert updates.check("2.4.0", fetch=lambda: dict(release(), prerelease=True)) is None


@pytest.mark.parametrize("bad", [{"digest": None}, {"name": "other.exe"}, {"size": 0},
                                 {"browser_download_url": "https://example.com/PuffcoMonitor.exe"}])
def test_unverifiable_asset_is_never_installed(bad):
    assert updates.check("2.4.0", fetch=lambda: release(**bad))["asset"] is None


def test_download_and_swap(tmp_path):
    exe = tmp_path / "Puffco Monitor.exe"
    exe.write_bytes(b"old")
    asset = {"url": "x", "size": len(BODY), "sha256": SHA}
    seen = []
    new = updates.download(asset, exe, seen.append, opener=lambda: io.BytesIO(BODY))
    assert exe.read_bytes() == b"old" and seen[-1] == 1
    updates.swap(new, exe)
    assert exe.read_bytes() == BODY and Path(f"{exe}.old").read_bytes() == b"old"
    updates.unswap(exe)
    assert exe.read_bytes() == b"old"
    updates.swap(exe.with_name("n") if exe.with_name("n").write_bytes(BODY) else None, exe)
    updates.cleanup(exe, tries=1)
    assert [p.name for p in tmp_path.iterdir()] == [exe.name]


@pytest.mark.parametrize("body", [BODY[:-1], BODY + b"x", b"X" + BODY[1:]])
def test_bad_download_leaves_nothing(tmp_path, body):
    exe = tmp_path / "a.exe"
    exe.write_bytes(b"old")
    with pytest.raises(RuntimeError):
        updates.download({"url": "x", "size": len(BODY), "sha256": SHA}, exe, opener=lambda: io.BytesIO(body))
    assert [p.name for p in tmp_path.iterdir()] == ["a.exe"]


def test_failed_swap_keeps_the_old_version(tmp_path):
    exe = tmp_path / "a.exe"
    exe.write_bytes(b"old")
    with pytest.raises(OSError):
        updates.swap(tmp_path / "missing.new", exe)
    assert exe.read_bytes() == b"old"


def test_every_color_has_pictures():
    eds = json.loads((ROOT / "editions.json").read_text(encoding="utf-8"))["editions"]
    assert len(eds) == len({e["id"] for e in eds}) == 12
    for e in eds:
        for view in ("front", "side"):
            d = ROOT / "rigs" / f"{e['name']} ({view})"
            meta = json.loads((d / "rig.json").read_text())
            assert all((d / f).is_file() for f in ("rig.png", "glass.png", "base.png", "knob.png"))
            assert all(0 <= v <= 1 for k in ("mouth", "glow", "bubbles", "base") for v in meta[k])


def test_versions_match():
    v = re.search(r'^VERSION = "([\d.]+)"', (ROOT / "puffco_monitor.py").read_text(encoding="utf-8"), re.M)[1]
    t = (ROOT / "version.txt").read_text()
    assert t.count(f"'{v}'") == 2 and f"filevers=({', '.join(v.split('.'))}, 0)" in t


def test_update_replaces_only_our_old_model(tmp_path):
    src = (ROOT / "puffco_monitor.py").read_text(encoding="utf-8")
    code = src[src.index("OLD_MODELS = "):src.index("\n\n\n", src.index("def ensure_default_models"))]
    res, mine = tmp_path / "res", tmp_path / "models"
    (res / "models").mkdir(parents=True)
    (res / "models" / "m.glb").write_bytes(b"new")
    env = {"RES": res, "MODELS_DIR": mine, "hashlib": hashlib, "shutil": shutil, "os": os}
    exec(code, env)
    run = env["ensure_default_models"]
    run()
    assert (mine / "m.glb").read_bytes() == b"new"          # first run
    (mine / "m.glb").write_bytes(b"old")
    run()
    assert (mine / "m.glb").read_bytes() == b"old"          # someone's own model stays
    env["OLD_MODELS"].add(hashlib.sha256(b"old").hexdigest())
    run()
    assert (mine / "m.glb").read_bytes() == b"new"          # a model we shipped before is replaced
    shipped = hashlib.sha256((ROOT / "models" / "peak_pro_hd.glb").read_bytes()).hexdigest()
    assert shipped not in re.findall(r"[0-9a-f]{64}", code)
