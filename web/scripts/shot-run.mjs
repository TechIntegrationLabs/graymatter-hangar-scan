// Screenshot a real run in the viewer.
// usage: node scripts/shot-run.mjs <base-url> <run-url> <out-prefix> [seek-fraction]
import { existsSync } from "node:fs";
import { chromium } from "playwright-core";

const [base, run, out, frac = "0.6"] = process.argv.slice(2);
const exe = ["C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/usr/bin/google-chrome"].find(existsSync);
const browser = await chromium.launch({ executablePath: exe, args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
for (const [w, h, tag] of [[1440, 900, "desktop"], [375, 812, "mobile"]]) {
  const page = await (await browser.newContext({ viewport: { width: w, height: h } })).newPage();
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(`${base}/?run=${encodeURIComponent(run)}`);
  await page.waitForTimeout(9000);
  const slider = page.locator('input[type="range"]').first();
  if (await slider.count()) {
    const box = await slider.boundingBox();
    if (box) await page.mouse.click(box.x + box.width * Number(frac), box.y + box.height / 2);
  }
  await page.waitForTimeout(2500);
  await page.screenshot({ path: `${out}-${tag}.png` });
  console.log(tag, "errors:", errors.slice(0, 5));
}
await browser.close();
