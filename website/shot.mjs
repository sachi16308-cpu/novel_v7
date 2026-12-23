import { spawn } from "node:child_process";
import fs from "node:fs";

const chrome = "C:/Program Files/Google/Chrome/Application/chrome.exe";
const userDir = "C:/Temp/wingsaga-shot";
const proc = spawn(chrome, [
  "--headless=new",
  "--remote-debugging-port=9333",
  `--user-data-dir=${userDir}`,
  "--no-first-run",
  "--hide-scrollbars",
  "about:blank",
], { stdio: "ignore" });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
await sleep(2500);

const targets = await (await fetch("http://127.0.0.1:9333/json/list")).json();
const page = targets.find((t) => t.type === "page");
const ws = new WebSocket(page.webSocketDebuggerUrl);
let id = 0;
const pending = new Map();
ws.onmessage = (e) => {
  const msg = JSON.parse(e.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
};
await new Promise((r) => (ws.onopen = r));
const send = (method, params = {}) => new Promise((resolve) => {
  const msgId = ++id;
  pending.set(msgId, resolve);
  ws.send(JSON.stringify({ id: msgId, method, params }));
});

await send("Page.enable");
await send("Emulation.setDeviceMetricsOverride", {
  width: 1512, height: 935, deviceScaleFactor: 1, mobile: false,
});
await send("Page.navigate", { url: "http://localhost:4173/" });
await sleep(5000);
const shot = await send("Page.captureScreenshot", { format: "png" });
fs.writeFileSync("desktop-check.png", Buffer.from(shot.result.data, "base64"));

// Report whether drawer blocks are visible at desktop width.
const probe = await send("Runtime.evaluate", {
  expression: `(() => {
    const sel = ['.mobile-nav-top', '.mobile-nav-heading', 'a.mobile-nav-write', '.mobile-nav-appearance', '.mobile-nav-close'];
    return sel.map((s) => {
      const el = document.querySelector(s);
      if (!el) return s + ': missing';
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      return s + ': display=' + cs.display + ' w=' + Math.round(r.width) + ' h=' + Math.round(r.height);
    }).join(' | ');
  })()`,
  returnByValue: true,
});
console.log(probe.result.result.value);

ws.close();
proc.kill();
