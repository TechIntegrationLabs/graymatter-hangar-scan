// Screenshot the API's upload page (api/static/index.html) at desktop and mobile widths.
// usage: node scripts/shot-upload.mjs <out-prefix>
import { existsSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { chromium } from "playwright-core";

const out = process.argv[2] ?? "upload";
const exe = ["C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/usr/bin/google-chrome"].find(existsSync);
const url = pathToFileURL(resolve("../api/static/index.html")).href;
const browser = await chromium.launch({ executablePath: exe });
for (const [w, h, tag] of [[1440, 900, "desktop"], [375, 812, "mobile"]]) {
  const page = await (await browser.newContext({ viewport: { width: w, height: h } })).newPage();
  await page.goto(url);
  await page.locator("#q-fast").check();
  const sw = await page.evaluate(() => document.documentElement.scrollWidth);
  const small = await page.evaluate(() => [...document.querySelectorAll(".opt,button,input[type=file],input[type=email]")]
    .filter((e) => e.getBoundingClientRect().height < 44).length);
  await page.screenshot({ path: `${out}-${tag}.png`, fullPage: true });
  console.log(tag, "scrollWidth", sw, "viewport", w, "targets under 44px:", small);
}
await browser.close();
