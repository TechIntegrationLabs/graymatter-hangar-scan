// Headless check: serves dist/ with vite preview, takes screenshots, reports console errors.
// usage: node scripts/screenshots.mjs [chrome-path]
import { spawn } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const here = dirname(fileURLToPath(import.meta.url));
const web = join(here, "..");
const shots = join(web, "screenshots");
mkdirSync(shots, { recursive: true });
const candidates = [
  process.argv[2],
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
].filter(Boolean);
const exe = candidates.find((p) => existsSync(p));
if (!exe) throw new Error("no chrome/edge found; pass the path as argv[2]");

const PORT = 4173;
const srv = spawn(process.execPath, [join(web, "node_modules", "vite", "bin", "vite.js"), "preview", "--port", String(PORT), "--strictPort"], { cwd: web, stdio: "ignore" });
await new Promise((r) => setTimeout(r, 2500));

const browser = await chromium.launch({ executablePath: exe, args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--enable-webgl"] });
const errors = [];
async function shoot(name, w, h, steps) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 1, hasTouch: w < 500 });
  const page = await ctx.newPage();
  page.on("console", (m) => { if (m.type() === "error") errors.push(`[${name}] ${m.text()}`); });
  page.on("pageerror", (e) => errors.push(`[${name}] pageerror ${e.message}`));
  await page.goto(`http://localhost:${PORT}/`);
  await page.waitForSelector("canvas", { timeout: 30000 });
  await page.waitForTimeout(5000);
  await steps(page);
  await page.screenshot({ path: join(shots, `${name}.png`) });
  await ctx.close();
}
const seekTo = (page, frac) =>
  page.evaluate((f) => {
    const el = document.querySelector('input[aria-label="Timeline scrubber"]');
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    set.call(el, String(parseFloat(el.max) * f));
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }, frac);

await shoot("desktop-overview", 1440, 900, async (p) => { await seekTo(p, 0.5); await p.waitForTimeout(1200); });
await shoot("desktop-follow-capture", 1440, 900, async (p) => {
  await p.click("text=Follow");
  await seekTo(p, 0.2);
  await p.mouse.move(530, 450);
  for (let i = 0; i < 6; i++) { await p.mouse.wheel(0, -250); await p.waitForTimeout(80); }
  await p.waitForTimeout(1500);
});
await shoot("robot-closeup", 1000, 700, async (p) => {
  await p.click("text=Follow");
  await seekTo(p, 0.12);
  await p.mouse.move(400, 350);
  for (let i = 0; i < 8; i++) { await p.mouse.wheel(0, -200); await p.waitForTimeout(60); }
  await p.waitForTimeout(1500);
});
await shoot("desktop-top-end", 1440, 900, async (p) => { await p.click("button:has-text('Top')"); await seekTo(p, 1); await p.waitForTimeout(1200); });
await shoot("mobile-375", 375, 812, async (p) => { await seekTo(p, 0.55); await p.waitForTimeout(1200); });
await shoot("mobile-375-sheet", 375, 812, async (p) => { await p.click(".sheet-handle"); await p.waitForTimeout(800); });
await browser.close();
srv.kill();
console.log(errors.length ? `console errors:\n${errors.join("\n")}` : "no console errors");
process.exit(0);
