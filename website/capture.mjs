import { spawn } from "node:child_process";
import fs from "node:fs";

const chrome = "C:/Program Files/Google/Chrome/Application/chrome.exe";
const port = Number(process.env.PORT || 9341);
const base = process.env.BASE || "http://localhost:5199";
const theme = process.env.THEME || "light";
const shots = JSON.parse(process.env.SHOTS || "[]");

let proc = null;
try { await fetch(`http://127.0.0.1:${port}/json/version`); } catch {
  proc = spawn(chrome, [
    "--headless=new", `--remote-debugging-port=${port}`,
    `--user-data-dir=C:/Temp/wingsaga-cap-${Date.now()}`,
    "--no-first-run", "--hide-scrollbars", "--disable-gpu", "about:blank",
  ], { stdio: "ignore" });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let targets = null;
for (let i = 0; i < 40; i++) {
  await sleep(500);
  try { targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json(); break; } catch {}
}
if (!targets) throw new Error("Chrome did not start");
const page = targets.find((t) => t.type === "page");
const ws = new WebSocket(page.webSocketDebuggerUrl);
let id = 0; const pending = new Map();
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } };
await new Promise((r) => (ws.onopen = r));
const send = (method, params = {}) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
await send("Page.enable");
await send("Runtime.enable");
const token = process.env.TOKEN || "";
await send("Page.addScriptToEvaluateOnNewDocument", {
  source: `try { localStorage.setItem("nh-theme", ${JSON.stringify(theme)}); localStorage.setItem("wingsaga_privacy_choice_v1", "1"); ${token ? `localStorage.setItem("novelhub_web_token", ${JSON.stringify(token)});` : ""} } catch(e){}`,
});

for (const shot of shots) {
  const { name, path, width = 1440, height = 900, mobile = false, full = false, wait = 4000, js = "", dark, evalJs } = shot;
  const useTheme = dark === undefined ? theme : (dark ? "dark" : "light");
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile });
  await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: useTheme }] });
  await send("Page.navigate", { url: base + path });
  await sleep(600);
  await send("Runtime.evaluate", { expression: `try{localStorage.setItem("nh-theme",${JSON.stringify(useTheme)});localStorage.setItem("wingsaga_privacy_choice_v1","1");localStorage.setItem("wingsaga_privacy_consent_v1","{\\"essential\\":true}");}catch(e){}` });
  await sleep(wait);
  if (js) { await send("Runtime.evaluate", { expression: js, awaitPromise: true, returnByValue: true }); await sleep(700); }
  if (evalJs) {
    const r = await send("Runtime.evaluate", { expression: evalJs, returnByValue: true });
    console.log(name, "=>", JSON.stringify(r.result?.result?.value));
  }
  const params = { format: "png" };
  if (full) {
    const m = await send("Page.getLayoutMetrics");
    const cs = m.result.cssContentSize;
    params.clip = { x: 0, y: 0, width: cs.width, height: Math.min(cs.height, 9000), scale: 1 };
    params.captureBeyondViewport = true;
  }
  const img = await send("Page.captureScreenshot", params);
  if (img.result?.data) fs.writeFileSync(`shots/${name}.png`, Buffer.from(img.result.data, "base64"));
  console.log("saved", name);
}
ws.close(); if (proc) proc.kill();
