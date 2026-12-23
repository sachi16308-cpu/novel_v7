import { spawn } from "node:child_process";
import fs from "node:fs";

const chrome = "C:/Program Files/Google/Chrome/Application/chrome.exe";
const proc = spawn(chrome, ["--headless=new","--remote-debugging-port=9334","--user-data-dir=C:/Temp/wingsaga-shot2","--no-first-run","--hide-scrollbars","about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
await sleep(2500);
const targets = await (await fetch("http://127.0.0.1:9334/json/list")).json();
const page = targets.find((t) => t.type === "page");
const ws = new WebSocket(page.webSocketDebuggerUrl);
let id = 0; const pending = new Map();
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } };
await new Promise((r) => (ws.onopen = r));
const send = (method, params = {}) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
await send("Page.enable");
for (const w of [1400, 1300, 1200, 1150]) {
  await send("Emulation.setDeviceMetricsOverride", { width: w, height: 900, deviceScaleFactor: 1, mobile: false });
  await send("Page.navigate", { url: "http://localhost:4173/" });
  await sleep(3500);
  const probe = await send("Runtime.evaluate", {
    expression: `(() => {
      const a = document.querySelector('.mobile-nav-appearance');
      const nav = document.querySelector('#primary-navigation');
      const mt = document.querySelector('.menu-toggle');
      return [innerWidth, a ? getComputedStyle(a).display + '/' + Math.round(a.getBoundingClientRect().width) : 'none',
        nav ? getComputedStyle(nav).display + ' vis=' + getComputedStyle(nav).visibility + ' pos=' + getComputedStyle(nav).position : 'nonav',
        mt ? getComputedStyle(mt).display : 'nomenu'].join(' | ');
    })()`, returnByValue: true,
  });
  console.log(w, "=>", probe.result.result.value);
  const shot = await send("Page.captureScreenshot", { format: "png" });
  fs.writeFileSync(`check-${w}.png`, Buffer.from(shot.result.data, "base64"));
}
ws.close(); proc.kill();
