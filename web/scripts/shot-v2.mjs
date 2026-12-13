// Screenshot a run at several mission times, desktop and mobile, and report console errors.
// usage: node scripts/shot-v2.mjs <base-url> <run-url> <out-prefix> [t1,t2,...|end] [cam]
import { existsSync } from "node:fs";
import { chromium } from "playwright-core";

const [base, run, out, times = "0,110,520,end", cam = ""] = process.argv.slice(2);
const exe = ["C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/usr/bin/google-chrome"].find(existsSync);
const browser = await chromium.launch({ executablePath: exe, args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
let totalErrors = 0;
const views = (process.env.VIEWS ?? "desktop,mobile").split(",");
for (const [w, h, tag] of [[1440, 900, "desktop"], [375, 812, "mobile"]].filter((v) => views.includes(v[2]))) {
  const page = await (await browser.newContext({ viewport: { width: w, height: h } })).newPage();
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(`${base}/?run=${encodeURIComponent(run)}`);
  await page.waitForFunction(() => window.__viewer?.ready() && window.__viewer.cloudLoaded(), null, { timeout: 60000 }).catch(() => {});
  await page.waitForTimeout(3000);
  if (cam.startsWith("follow:")) await page.evaluate((id) => window.__viewer.follow(id), cam.slice(7));
  else if (cam) await page.evaluate((c) => window.__viewer.setCam(c), cam);
  for (const tk of times.split(",")) {
    await page.evaluate((v) => window.__viewer.seek(v === "end" ? window.__viewer.duration() : Number(v)), tk);
    await page.waitForTimeout(1800);
    await page.screenshot({ path: `${out}-${tag}-${tk}.png`, timeout: 180000 });
  }
  console.log(tag, "console errors:", errors.length, errors.slice(0, 5));
  totalErrors += errors.length;
}
await browser.close();
console.log("TOTAL console errors:", totalErrors);
