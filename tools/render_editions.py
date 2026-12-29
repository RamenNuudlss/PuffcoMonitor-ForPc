"""Draws the photo-style pictures for every color in editions.json from the 3D model.

    pip install playwright pillow numpy  (and have Chrome installed)
    python tools/render_editions.py [edition ids...]

Writes rigs/<Name> (front) and rigs/<Name> (side): the same files add_rig.py makes from a
photo. Daybreak is skipped, since it has real photos. Run it again after changing editions.json.
"""
import base64
import http.server
import io
import json
import shutil
import sys
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
W, H, TOP, BOTTOM = 700, 1480, 40, 1440
PAGE = """<canvas id=c></canvas><script type=module>
import { createRig3D, loadEditions } from '/rig3d.js';
import { MeshBasicMaterial } from '/vendor/three-lite.js';
const eds = await loadEditions(), c = document.getElementById('c');
const r = await createRig3D(c, '/models/peak_pro_hd.glb', { quality: 'high' });
const parts = []; r.model.traverse(o => o.isMesh && parts.push(o));
const real = parts.map(o => o.material), W = new MeshBasicMaterial({ color: 0xffffff, toneMapped: false }), K = new MeshBasicMaterial({ color: 0 });
window.shot = (id, view, pass) => {
  r.setEdition(eds.find(e => e.id === id));
  r.layout(%d, %d, %d, %d, view, 3);
  const lit = { glass: ['Glass', 'GlassPercolator'], base: ['LightRing'] }[pass];
  parts.forEach((o, i) => {
    o.visible = pass === 'knob' ? o.name.startsWith('Carb') : pass === 'rig' ? !o.name.startsWith('Carb') : true;
    o.material = lit ? (lit.includes(o.name) ? W : K) : real[i];
  });
  const s = { phase: 'standby', prog: 0, ring: 0.06, glass: 0, heat: 0, fill: 1, color: [1, 1, 1], editionLight: true, motion: 'still' };
  const m = r.frame(0.016, 0, s, null), out = c.toDataURL('image/png');
  parts.forEach((o, i) => { o.visible = true; o.material = real[i]; });
  return { png: out.split(',')[1], mouth: m.mouth };
};
window.ready = true;
</script>""" % (W, H, TOP, BOTTOM)


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript"}

    def __init__(self, *a):
        super().__init__(*a, directory=str(ROOT))

    def do_GET(self):
        if self.path != "/_render":
            return super().do_GET()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE.encode())

    def log_message(self, *a):
        pass


def main(only):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    eds = json.loads((ROOT / "editions.json").read_text(encoding="utf-8"))["editions"]
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader",
                                                      "--enable-unsafe-swiftshader"])
        pg = b.new_page()
        pg.goto(f"http://127.0.0.1:{srv.server_port}/_render")
        pg.wait_for_function("window.ready", timeout=120000)

        def shot(*a):
            r = pg.evaluate("a => shot(...a)", list(a))
            return Image.open(io.BytesIO(base64.b64decode(r["png"]))).convert("RGBA"), r["mouth"]

        for e in eds:
            if e.get("original") or (only and e["id"] not in only):
                continue
            for view in ("front", "side"):
                rig, mouth = shot(e["id"], view, "rig")
                knob, _ = shot(e["id"], view, "knob")
                masks = {k: np.asarray(shot(e["id"], view, k)[0])[..., 0] > 128 for k in ("glass", "base")}
                full = np.maximum(np.asarray(rig)[..., 3], np.asarray(knob)[..., 3]) > 8
                ys, xs = np.where(full)
                m = 34
                x0, x1, y0, y1 = max(0, xs.min() - m), min(W, xs.max() + m + 1), max(0, ys.min() - m), min(H, ys.max() + m + 1)
                w, h = int(x1 - x0), int(y1 - y0)
                fx, fy = (lambda v: round(float(v - x0) / w, 4)), (lambda v: round(float(v - y0) / h, 4))
                name = f"{e['name']} ({view})"
                out = ROOT / "rigs" / name
                shutil.rmtree(out, ignore_errors=True)
                out.mkdir(parents=True)
                rig.crop((x0, y0, x1, y1)).save(out / "rig.png", optimize=True)
                for k, mk in masks.items():
                    im = Image.fromarray((mk[y0:y1, x0:x1] * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.5))
                    Image.merge("LA", (Image.new("L", im.size, 255), im)).save(out / f"{k}.png", optimize=True)
                kx0, ky0, kx1, ky1 = knob.getbbox()
                kx0, ky0, kx1, ky1 = kx0 - 2, ky0 - 2, kx1 + 2, ky1 + 2
                knob.crop((kx0, ky0, kx1, ky1)).save(out / "knob.png", optimize=True)
                gy, gx = np.where(masks["glass"])
                low = gy > np.percentile(gy, 70)
                by, bx = np.where(masks["base"])
                meta = {"name": name, "view": view, "width": w, "height": h, "accent": e["accent"],
                        "mouth": [fx(mouth[0] * W), fy(mouth[1] * H)],
                        "glow": [fx(gx[low].mean()), fy(gy.max())],
                        "bubbles": [fx(np.percentile(gx[low], 15)), fy(np.percentile(gy[low], 5)),
                                    fx(np.percentile(gx[low], 85)), fy(gy.max() - 12)],
                        "base": [fx(bx.min()), fy(by.min()), fx(bx.max()), fy(ys.max())],
                        "knob": {"box": [fx(kx0), fy(ky0), fx(kx1), fy(ky1)], "pivot": [fx((kx0 + kx1) / 2), fy(ky1)]}}
                (out / "rig.json").write_text(json.dumps(meta, indent=2))
                print(name, w, "x", h, sum(f.stat().st_size for f in out.iterdir()) // 1024, "KB")
        b.close()


if __name__ == "__main__":
    main(sys.argv[1:])
