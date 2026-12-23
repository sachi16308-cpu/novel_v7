import asyncio
import json
import subprocess
import time
import urllib.request
from pathlib import Path

import websockets

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 9333
BASE = "https://wingsaga.com"
ROUTES = [
    "/",
    "/login",
    "/genres/Romance",
    "/tags/love",
    "/community",
    "/contests",
    "/audiobooks",
    "/subscription",
    "/account/help",
    "/account/contact",
    "/account/terms",
    "/account/privacy",
    "/account/cookies",
]
WIDTHS = [(360, 800), (390, 844), (768, 1024), (1024, 768), (1440, 900)]


async def cdp(ws, msg_id, method, params=None):
    await ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
    while True:
        data = json.loads(await ws.recv())
        if data.get("id") == msg_id:
            return data


async def audit(ws, route, width, height):
    await cdp(ws, 1, "Emulation.setDeviceMetricsOverride", {
        "width": width, "height": height, "deviceScaleFactor": 1, "mobile": width < 768,
    })
    await cdp(ws, 2, "Page.navigate", {"url": BASE + route})
    await asyncio.sleep(4.5)
    expr = r"""
    (() => {
      const vw = document.documentElement.clientWidth;
      const docW = Math.max(document.documentElement.scrollWidth, document.body.scrollWidth);
      const out = [];
      const seen = new Set();
      for (const el of document.querySelectorAll('body *')) {
        const cs = getComputedStyle(el);
        if (cs.position === 'fixed') continue;
        const r = el.getBoundingClientRect();
        if (r.width < 1 || r.height < 1) continue;
        if (r.right > vw + 2 || r.left < -2) {
          const key = (el.tagName + ' ' + (el.className && typeof el.className === 'string' ? el.className : '') + ' ' + Math.round(r.left) + ':' + Math.round(r.right)).slice(0, 180);
          if (!seen.has(key)) { seen.add(key); out.push({ key, left: Math.round(r.left), right: Math.round(r.right), width: Math.round(r.width) }); }
        }
      }
      return { vw, docW, overflow: docW - vw, items: out.slice(0, 14) };
    })()
    """
    res = await cdp(ws, 3, "Runtime.evaluate", {"expression": expr, "returnByValue": True})
    return res.get("result", {}).get("result", {}).get("value")


async def main():
    profile = Path.cwd() / ".chrome-audit"
    proc = subprocess.Popen([
        CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
        f"--remote-debugging-port={PORT}", f"--user-data-dir={profile}", "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(40):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list"))
                page = next(t for t in tabs if t.get("type") == "page")
                break
            except Exception:
                time.sleep(0.5)
        else:
            raise SystemExit("Chrome did not start")
        async with websockets.connect(page["webSocketDebuggerUrl"], max_size=20_000_000) as ws:
            await cdp(ws, 1, "Page.enable")
            await cdp(ws, 2, "Runtime.enable")
            for route in ROUTES:
                for width, height in WIDTHS:
                    try:
                        res = await audit(ws, route, width, height)
                    except Exception as exc:
                        print(f"{route} @ {width}: ERROR {exc}", flush=True)
                        continue
                    if not res:
                        print(f"{route} @ {width}: no result", flush=True)
                        continue
                    flag = "OVERFLOW" if res["overflow"] > 2 else "ok"
                    print(f"{route} @ {width}: {flag} doc={res['docW']} vw={res['vw']} (+{res['overflow']})", flush=True)
                    for item in res["items"]:
                        print(f"    {item['key']} [{item['left']}..{item['right']}]", flush=True)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    asyncio.run(main())
